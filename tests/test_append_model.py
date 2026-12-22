"""Tests for appending models to multi-model nodes via Resolution(operation='add')."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web

from core.contracts import (
    CustomNodeMetadata,
    Resolution,
    ResolvedModel,
)
from core.custom_nodes.base import CustomNodeModelAdapter
from core.custom_nodes.h3_lora_stack import (
    _load_rows as _load_h3_rows,
    append_model as append_h3_model,
)
from core.custom_nodes.lora_manager import (
    append_model as append_lora_manager_model,
)
from core.custom_nodes.registry import can_append_custom_node_model
from core.custom_nodes.rgthree_power_lora_loader import (
    append_model as append_power_lora_model,
)
from core.resolver import apply_resolution
from core.routes.context import RouteContext
from core.routes.workflow_analysis import register_workflow_analysis_routes
from core.type_utils import to_bool
from core.workflow_updater import (
    sync_workflow_node_model_links,
    update_model_path,
)


def _request(payload):
    return SimpleNamespace(json=AsyncMock(return_value=payload))


def _build_routes():
    routes = type(
        "_Routes",
        (),
        {
            "__init__": lambda self: setattr(self, "handlers", {}),
            "get": lambda self, path: lambda handler: (
                self.handlers.__setitem__(("GET", path), handler) or handler
            ),
            "post": lambda self, path: lambda handler: (
                self.handlers.__setitem__(("POST", path), handler) or handler
            ),
        },
    )()
    extension = SimpleNamespace(
        analysis_progress=MagicMock(),
        _update_analysis_progress=MagicMock(),
        logger=MagicMock(),
    )
    values = {
        "analyze_and_find_matches": MagicMock(),
        "apply_resolution": apply_resolution,
        "asyncio": asyncio,
        "download_available": False,
        "fetch_remote_file_size_cached": MagicMock(return_value=None),
        "get_filename_from_path": lambda p: p.replace("\\", "/").split("/")[-1],
        "get_popular_model_url": MagicMock(return_value=None),
        "get_progress_response": MagicMock(return_value={}),
        "invalidate_local_hash_match_cache": MagicMock(),
        "json_api_endpoint": lambda _name, **_kwargs: (lambda handler: handler),
        "routes": routes,
        "search_local_matches": MagicMock(return_value=[]),
        "search_model_list": MagicMock(return_value=None),
        "should_skip_existing_custom_node_reference": MagicMock(return_value=False),
        "self": extension,
        "to_bool": to_bool,
        "web": web,
    }
    register_workflow_analysis_routes(RouteContext(values))
    return routes.handlers


def test_resolution_operation_validation_and_normalization():
    default_res = Resolution.from_mapping(
        {
            "node_id": 1,
            "widget_index": 0,
            "resolved_path": "a.safetensors",
        }
    )
    assert default_res.operation == "replace"

    add_res = Resolution.from_mapping(
        {
            "node_id": 1,
            "widget_index": 2,
            "resolved_path": "a.safetensors",
            "operation": "append",
        }
    )
    assert add_res.operation == "add"

    with pytest.raises(ValueError, match="operation"):
        Resolution.from_mapping(
            {
                "node_id": 1,
                "widget_index": 0,
                "resolved_path": "a.safetensors",
                "operation": "delete",
            }
        )

    with pytest.raises(TypeError, match="operation"):
        Resolution.from_mapping(
            {
                "node_id": 1,
                "widget_index": 0,
                "resolved_path": "a.safetensors",
                "operation": 123,
            }
        )


def test_custom_node_adapter_validates_append_model_callable():
    with pytest.raises(TypeError, match="append_model"):
        CustomNodeModelAdapter(
            adapter_id="test",
            node_types=("TestNode",),
            append_model="not-callable",
        )


@pytest.mark.parametrize(
    ("node_type", "expected"),
    [
        ("Lora Loader (LoraManager)", True),
        ("LoraLoaderV2", True),
        ("Lora Stacker (LoraManager)", True),
        ("Power Lora Loader (rgthree)", True),
        ("H3VideoLoraStackForImage", True),
        ("LoraLoader", False),
        ("CheckpointLoaderSimple", False),
        ("Smart Model Loader [SML2]", False),
    ],
)
def test_can_append_custom_node_model(node_type, expected):
    assert can_append_custom_node_model(node_type) is expected


@pytest.mark.parametrize(
    "node_type",
    [
        "Lora Loader (LoraManager)",
        "LoraLoaderV2",
        "Lora Stacker (LoraManager)",
    ],
)
def test_lora_manager_append_keeps_existing_and_syncs_text_and_named_values(node_type):
    node = {
        "id": 262,
        "type": node_type,
        "widgets_values": [
            None,
            "<lora:existing_lora:0.7>",
            [
                {
                    "name": "existing_lora",
                    "strength": 0.7,
                    "clipStrength": 0.7,
                    "active": True,
                    "expanded": True,
                    "locked": True,
                }
            ],
        ],
        "widgets_values_named": {
            "text": "<lora:existing_lora:0.7>",
            "loras": [{"name": "existing_lora", "strength": 0.7, "active": True}],
        },
    }
    resolved = ResolvedModel(
        path="C:/loras/added_lora.safetensors",
        filename="added_lora.safetensors",
        relative_path="sub/added_lora.safetensors",
        category="loras",
    )

    result = append_lora_manager_model(
        node,
        2,
        resolved,
        CustomNodeMetadata(adapter_id="lora-manager", original_identity="existing_lora"),
    )

    assert result is True
    assert node["widgets_values"][1] == "<lora:existing_lora:0.7> <lora:added_lora:1>"
    assert node["widgets_values"][2] == [
        {
            "name": "existing_lora",
            "strength": 0.7,
            "clipStrength": 0.7,
            "active": True,
            "expanded": True,
            "locked": True,
        },
        {
            "name": "added_lora",
            "strength": 1.0,
            "clipStrength": 1.0,
            "active": True,
            "expanded": False,
            "locked": False,
        },
    ]
    assert node["widgets_values_named"]["text"] == node["widgets_values"][1]
    assert node["widgets_values_named"]["loras"] == node["widgets_values"][2]
    assert node["widgets_values_named"]["loras"] is not node["widgets_values"][2]


def test_lora_manager_append_handles_empty_list_and_rejects_duplicate():
    node = {
        "id": 10,
        "type": "Lora Loader (LoraManager)",
        "widgets_values": [None, "", []],
    }
    first = ResolvedModel(relative_path="folder/style_one.safetensors", category="loras")

    assert append_lora_manager_model(node, 2, first, CustomNodeMetadata()) is True
    assert node["widgets_values"][1] == "<lora:style_one:1>"
    assert [item["name"] for item in node["widgets_values"][2]] == ["style_one"]

    duplicate = ResolvedModel(filename="STYLE_ONE.safetensors", category="loras")
    assert append_lora_manager_model(node, 2, duplicate, CustomNodeMetadata()) is False
    assert node["widgets_values"][1] == "<lora:style_one:1>"
    assert len(node["widgets_values"][2]) == 1


def test_power_lora_append_preserves_slots_resets_strength_two_and_syncs_named():
    node = {
        "id": 31,
        "type": "Power Lora Loader (rgthree)",
        "widgets_values": [
            {},
            {"type": "PowerLoraLoaderHeaderWidget"},
            {
                "on": False,
                "lora": "existing.safetensors",
                "strength": 0.5,
                "strengthTwo": 0.25,
            },
            {},
            "",
        ],
        "widgets_values_named": {
            "divider": {},
            "PowerLoraLoaderHeaderWidget": {"type": "PowerLoraLoaderHeaderWidget"},
            "lora_1": {
                "on": False,
                "lora": "existing.safetensors",
                "strength": 0.5,
                "strengthTwo": 0.25,
            },
            "➕ Add Lora": "",
        },
    }
    resolved = ResolvedModel(
        filename="extra.safetensors",
        relative_path="styles/extra.safetensors",
        category="loras",
    )

    assert append_power_lora_model(node, 2, resolved, CustomNodeMetadata()) is True
    assert node["widgets_values"][2]["lora"] == "existing.safetensors"
    assert node["widgets_values"][2]["on"] is False
    assert node["widgets_values"][3] == {
        "on": True,
        "lora": "styles/extra.safetensors",
        "strength": 1.0,
        "strengthTwo": 1.0,
    }
    assert node["widgets_values"][4] == {}
    assert node["widgets_values"][5] == ""
    assert list(node["widgets_values_named"]) == [
        "divider",
        "PowerLoraLoaderHeaderWidget",
        "lora_1",
        "lora_2",
        "➕ Add Lora",
    ]
    assert node["widgets_values_named"]["lora_2"] == node["widgets_values"][3]


def test_power_lora_append_when_empty_inserts_before_sentinels():
    node = {
        "id": 32,
        "type": "Power Lora Loader (rgthree)",
        "widgets_values": [{}, {"type": "PowerLoraLoaderHeaderWidget"}, {}, ""],
        "widgets_values_named": {
            "divider": {},
            "PowerLoraLoaderHeaderWidget": {"type": "PowerLoraLoaderHeaderWidget"},
            "➕ Add Lora": "",
        },
    }
    resolved = ResolvedModel(relative_path="first.safetensors", category="loras")

    assert append_power_lora_model(node, 2, resolved, CustomNodeMetadata()) is True
    assert node["widgets_values"][2] == {
        "on": True,
        "lora": "first.safetensors",
        "strength": 1.0,
    }
    assert node["widgets_values"][3:] == [{}, ""]
    assert list(node["widgets_values_named"]) == [
        "divider",
        "PowerLoraLoaderHeaderWidget",
        "lora_1",
        "➕ Add Lora",
    ]


@pytest.mark.parametrize("stored_as_string", [True, False])
def test_h3_lora_stack_append_preserves_format_and_syncs_named(stored_as_string):
    initial_rows = [{"enabled": True, "name": "h3/old.safetensors", "strength": 0.6}]
    initial_value = json.dumps(initial_rows, separators=(",", ":")) if stored_as_string else initial_rows
    node = {
        "id": 44,
        "type": "H3VideoLoraStackForImage",
        "widgets_values": [initial_value],
        "widgets_values_named": {"loras": initial_value if stored_as_string else list(initial_rows)},
    }
    resolved = ResolvedModel(
        filename="new.safetensors",
        relative_path="h3/new.safetensors",
        category="loras",
    )

    assert append_h3_model(node, 0, resolved, CustomNodeMetadata()) is True
    rows, out_is_string = _load_h3_rows(node["widgets_values"][0])
    assert out_is_string is stored_as_string
    assert rows == [
        {"enabled": True, "name": "h3/old.safetensors", "strength": 0.6},
        {"enabled": True, "name": "h3/new.safetensors", "strength": 1.0},
    ]
    named_rows, named_is_string = _load_h3_rows(node["widgets_values_named"]["loras"])
    assert named_is_string is stored_as_string
    assert named_rows == rows


def test_update_model_path_add_supports_subgraph_and_refuses_single_slot_nodes():
    workflow = {
        "nodes": [
            {
                "id": 5,
                "type": "LoraLoader",
                "widgets_values": ["old.safetensors", 1.0, 1.0],
            }
        ],
        "definitions": {
            "subgraphs": [
                {
                    "id": "sub-1",
                    "nodes": [
                        {
                            "id": 12,
                            "type": "Lora Loader (LoraManager)",
                            "widgets_values": [
                                None,
                                "<lora:missing_a:1>",
                                [{"name": "missing_a", "strength": 1.0, "active": True}],
                            ],
                        }
                    ],
                }
            ]
        },
    }

    unsupported_res = Resolution.from_mapping(
        {
            "node_id": 5,
            "widget_index": 0,
            "resolved_path": "new.safetensors",
            "category": "loras",
            "operation": "add",
        }
    )
    assert update_model_path(workflow, unsupported_res) is False
    assert workflow["nodes"][0]["widgets_values"][0] == "old.safetensors"

    subgraph_add_res = Resolution.from_mapping(
        {
            "node_id": 12,
            "widget_index": 2,
            "subgraph_id": "sub-1",
            "is_top_level": False,
            "resolved_path": "folder/new_b.safetensors",
            "category": "loras",
            "operation": "add",
        }
    )
    assert update_model_path(workflow, subgraph_add_res) is True
    sub_node = workflow["definitions"]["subgraphs"][0]["nodes"][0]
    assert [item["name"] for item in sub_node["widgets_values"][2]] == [
        "missing_a",
        "new_b",
    ]


def test_sync_workflow_node_model_links_keeps_existing_link_on_add():
    workflow = {
        "nodes": [
            {
                "id": 262,
                "type": "Lora Loader (LoraManager)",
                "properties": {
                    "models": [
                        {
                            "name": "old.safetensors",
                            "url": "https://example.test/old",
                            "directory": "loras",
                        }
                    ]
                },
                "widgets_values": [None, "", []],
            }
        ]
    }
    add_res = Resolution.from_mapping(
        {
            "node_id": 262,
            "widget_index": 2,
            "original_path": "old.safetensors",
            "resolved_path": "new.safetensors",
            "category": "loras",
            "resolved_model": {
                "filename": "new.safetensors",
                "relative_path": "new.safetensors",
                "category": "loras",
                "download_url": "https://example.test/new",
            },
            "operation": "add",
        }
    )

    sync_workflow_node_model_links(workflow, [add_res])
    names = [item["name"] for item in workflow["nodes"][0]["properties"]["models"]]
    assert names == ["old.safetensors", "new.safetensors"]

    replace_res = Resolution.from_mapping(
        {
            "node_id": 262,
            "widget_index": 2,
            "original_path": "old.safetensors",
            "resolved_path": "replacement.safetensors",
            "category": "loras",
            "resolved_model": {
                "filename": "replacement.safetensors",
                "relative_path": "replacement.safetensors",
                "category": "loras",
                "download_url": "https://example.test/replacement",
            },
            "operation": "replace",
        }
    )
    sync_workflow_node_model_links(workflow, [replace_res])
    names_after_replace = [
        item["name"] for item in workflow["nodes"][0]["properties"]["models"]
    ]
    assert names_after_replace == ["new.safetensors", "replacement.safetensors"]


@pytest.mark.asyncio
async def test_resolve_route_handles_add_success_duplicate_unsupported_and_missing():
    handlers = _build_routes()
    workflow = {
        "nodes": [
            {
                "id": 262,
                "type": "Lora Loader (LoraManager)",
                "widgets_values": [
                    None,
                    "<lora:missing_one:1>",
                    [{"name": "missing_one", "strength": 1.0, "active": True}],
                ],
            },
            {
                "id": 9,
                "type": "LoraLoader",
                "widgets_values": ["old.safetensors", 1.0, 1.0],
            },
        ]
    }

    ok_resp = await handlers[("POST", "/model_resolver/resolve")](
        _request(
            {
                "workflow": workflow,
                "write_model_links": False,
                "resolutions": [
                    {
                        "node_id": 262,
                        "widget_index": 2,
                        "original_path": "missing_one",
                        "resolved_path": "extra_one.safetensors",
                        "category": "loras",
                        "resolved_model": {
                            "filename": "extra_one.safetensors",
                            "relative_path": "extra_one.safetensors",
                            "category": "loras",
                        },
                        "custom_node_adapter": "lora-manager",
                        "operation": "add",
                    }
                ],
            }
        )
    )
    ok_payload = json.loads(ok_resp.text)
    assert ok_resp.status == 200
    assert ok_payload["success"] is True
    assert ok_payload["added_count"] == 1
    assert ok_payload["skipped_count"] == 0
    assert ok_payload["requires_full_reload"] is True
    assert [item["name"] for item in ok_payload["workflow"]["nodes"][0]["widgets_values"][2]] == [
        "missing_one",
        "extra_one",
    ]

    dup_resp = await handlers[("POST", "/model_resolver/resolve")](
        _request(
            {
                "workflow": workflow,
                "write_model_links": False,
                "resolutions": [
                    {
                        "node_id": 262,
                        "widget_index": 2,
                        "original_path": "missing_one",
                        "resolved_path": "missing_one.safetensors",
                        "category": "loras",
                        "resolved_model": {
                            "filename": "missing_one.safetensors",
                            "relative_path": "missing_one.safetensors",
                            "category": "loras",
                        },
                        "custom_node_adapter": "lora-manager",
                        "operation": "add",
                    }
                ],
            }
        )
    )
    dup_payload = json.loads(dup_resp.text)
    assert dup_resp.status == 200
    assert dup_payload["success"] is False
    assert "already listed" in dup_payload["error"]
    assert "Use Apply" in dup_payload["error"]

    unsupported_resp = await handlers[("POST", "/model_resolver/resolve")](
        _request(
            {
                "workflow": workflow,
                "write_model_links": False,
                "resolutions": [
                    {
                        "node_id": 9,
                        "widget_index": 0,
                        "original_path": "old.safetensors",
                        "resolved_path": "new.safetensors",
                        "category": "loras",
                        "operation": "add",
                    }
                ],
            }
        )
    )
    unsupported_payload = json.loads(unsupported_resp.text)
    assert unsupported_resp.status == 200
    assert unsupported_payload["success"] is False
    assert "does not support adding" in unsupported_payload["error"]

    missing_resp = await handlers[("POST", "/model_resolver/resolve")](
        _request(
            {
                "workflow": workflow,
                "write_model_links": False,
                "resolutions": [
                    {
                        "node_id": 999,
                        "widget_index": 0,
                        "resolved_path": "new.safetensors",
                        "category": "loras",
                        "operation": "add",
                    }
                ],
            }
        )
    )
    missing_payload = json.loads(missing_resp.text)
    assert missing_resp.status == 200
    assert missing_payload["success"] is False
    assert "not found" in missing_payload["error"]
