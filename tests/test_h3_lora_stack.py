"""Tests for H3-Video-LoRA-Loader-for-Image custom node support."""

from types import SimpleNamespace
import json
import os
import tempfile
import unittest

from core.contracts import (
    CustomNodeMetadata,
    Resolution,
    ResolvedModel,
)
from core.custom_nodes.h3_lora_stack import (
    ADAPTER_ID,
    LORAS_WIDGET_INDEX,
    _dump_rows,
    _load_rows,
    analyze_references,
    has_potential_reference,
    update_model_path,
)
from core.custom_nodes.registry import (
    get_custom_node_model_adapter,
    get_custom_node_resolution_metadata,
)
from core.workflow.analysis import analyze_workflow_models
from core.workflow_transfer import transfer_models_to_workflow
from core.workflow_updater import update_model_path as update_workflow_model_path


class H3LoraStackTests(unittest.TestCase):
    def test_adapter_registration(self):
        adapter = get_custom_node_model_adapter("H3VideoLoraStackForImage")
        self.assertIsNotNone(adapter)
        self.assertEqual(ADAPTER_ID, adapter.adapter_id)
        self.assertEqual("loras", adapter.category_hint)
        self.assertEqual({0: "loras"}, dict(adapter.widget_categories))

    def test_load_and_dump_rows(self):
        rows = [{"enabled": True, "name": "h3/style.safetensors", "strength": 0.75}]
        dumped = _dump_rows(rows)
        loaded, stored_as_string = _load_rows(dumped)
        self.assertTrue(stored_as_string)
        self.assertEqual(rows, loaded)

        loaded_list, list_as_string = _load_rows(rows)
        self.assertFalse(list_as_string)
        self.assertEqual(rows, loaded_list)

        invalid, invalid_as_string = _load_rows("{not-a-list}")
        self.assertIsNone(invalid)
        self.assertTrue(invalid_as_string)

    def test_analyze_references_handles_disabled_and_zero_strength(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            existing_path = os.path.join(tmpdir, "H3", "existing.safetensors")
            existing_disabled_path = os.path.join(tmpdir, "H3", "existing_disabled.safetensors")
            os.makedirs(os.path.dirname(existing_path), exist_ok=True)
            for p in (existing_path, existing_disabled_path):
                with open(p, "wb") as handle:
                    handle.write(b"x")

            rows = [
                {"enabled": True, "name": "H3/existing.safetensors", "strength": 0.85},
                {"enabled": True, "name": "H3/missing.safetensors", "strength": 1.25},
                {"enabled": False, "name": "H3/existing_disabled.safetensors", "strength": 0.7},
                {"enabled": False, "name": "H3/missing_disabled.safetensors", "strength": 1.0},
                {"enabled": True, "name": "H3/zero.safetensors", "strength": 0},
                {"enabled": True, "name": "", "strength": 1.0},
            ]
            node = {
                "id": 29,
                "type": "H3VideoLoraStackForImage",
                "title": "H3 Image LoRA Stack",
                "inputs": [{"name": "model", "type": "MODEL", "link": 1}],
                "outputs": [{"name": "MODEL", "type": "MODEL", "links": [2]}],
                "widgets_values": [_dump_rows(rows)],
            }
            available = [
                ResolvedModel(
                    path=existing_path,
                    filename="existing.safetensors",
                    category="loras",
                    relative_path="H3/existing.safetensors",
                ),
                ResolvedModel(
                    path=existing_disabled_path,
                    filename="existing_disabled.safetensors",
                    category="loras",
                    relative_path="H3/existing_disabled.safetensors",
                ),
            ]

            refs = analyze_references(
                node,
                available_models=available,
                is_active=True,
                get_widget_name_hint=lambda n, idx: "loras",
            )
            self.assertEqual(3, len(refs))

            by_name = {ref.original_path: ref for ref in refs}
            self.assertTrue(by_name["H3/existing.safetensors"].exists)
            self.assertTrue(by_name["H3/existing.safetensors"].extra_value("active"))
            self.assertEqual(existing_path, by_name["H3/existing.safetensors"].extra_value("full_path"))
            self.assertEqual(0.85, by_name["H3/existing.safetensors"].extra_value("strength"))
            self.assertEqual(ADAPTER_ID, by_name["H3/existing.safetensors"].extra_value("custom_node_adapter"))

            self.assertTrue(by_name["H3/existing_disabled.safetensors"].exists)
            self.assertFalse(by_name["H3/existing_disabled.safetensors"].extra_value("active"))
            self.assertEqual(0.7, by_name["H3/existing_disabled.safetensors"].extra_value("strength"))

            self.assertFalse(by_name["H3/missing.safetensors"].exists)
            self.assertEqual(1.25, by_name["H3/missing.safetensors"].extra_value("strength"))
            self.assertEqual(
                "H3/missing.safetensors",
                by_name["H3/missing.safetensors"].extra_value("custom_node_original_identity"),
            )
            self.assertNotIn("H3/missing_disabled.safetensors", by_name)
            self.assertNotIn("H3/zero.safetensors", by_name)

    def test_has_potential_reference(self):
        self.assertTrue(
            has_potential_reference(
                {"widgets_values": [json.dumps([{"enabled": False, "name": "a.safetensors", "strength": 1}])]}
            )
        )
        self.assertFalse(has_potential_reference({"widgets_values": ["[]"]}))
        self.assertFalse(has_potential_reference({"widgets_values": ["not-json"]}))

    def test_malformed_json_does_not_leak_into_generic_analysis(self):
        workflow = {
            "nodes": [
                {
                    "id": 31,
                    "type": "H3VideoLoraStackForImage",
                    "inputs": [{"name": "model", "type": "MODEL", "link": 1}],
                    "outputs": [{"name": "MODEL", "type": "MODEL", "links": [2]}],
                    "widgets_values": ["{not-valid-json-payload"],
                }
            ]
        }
        refs = analyze_workflow_models(workflow, available_models=[])
        self.assertEqual([], refs)

    def test_update_model_path_end_to_end(self):
        rows = [
            {"enabled": True, "name": "MissingDir\\h3_motion.safetensors", "strength": 0.9},
            {"enabled": False, "name": "Other\\keep_me.safetensors", "strength": 0.5},
        ]
        workflow = {
            "nodes": [
                {
                    "id": 29,
                    "type": "H3VideoLoraStackForImage",
                    "inputs": [{"name": "model", "type": "MODEL", "link": 1}],
                    "outputs": [{"name": "MODEL", "type": "MODEL", "links": [2]}],
                    "widgets_values": [_dump_rows(rows)],
                    "widgets_values_named": {"loras": _dump_rows(rows)},
                }
            ]
        }

        refs = analyze_workflow_models(workflow, available_models=[])
        self.assertEqual(1, len(refs))
        ref = refs[0]
        self.assertEqual(ADAPTER_ID, ref.extra_value("custom_node_adapter"))

        metadata = get_custom_node_resolution_metadata(ref)
        self.assertEqual(
            CustomNodeMetadata(
                adapter_id=ADAPTER_ID,
                original_identity="MissingDir\\h3_motion.safetensors",
            ),
            metadata,
        )

        resolution = Resolution(
            node_id=29,
            widget_index=LORAS_WIDGET_INDEX,
            resolved_path="/models/loras/H3/h3_motion.safetensors",
            category="loras",
            resolved_model=ResolvedModel(
                path="/models/loras/H3/h3_motion.safetensors",
                filename="h3_motion.safetensors",
                category="loras",
                relative_path="H3/h3_motion.safetensors",
            ),
            custom_node_metadata=metadata,
        )
        self.assertTrue(update_workflow_model_path(workflow, resolution))

        updated_rows, stored_as_string = _load_rows(workflow["nodes"][0]["widgets_values"][0])
        self.assertTrue(stored_as_string)
        self.assertEqual("H3/h3_motion.safetensors", updated_rows[0]["name"])
        self.assertEqual(0.9, updated_rows[0]["strength"])
        self.assertTrue(updated_rows[0]["enabled"])
        self.assertEqual("Other\\keep_me.safetensors", updated_rows[1]["name"])
        self.assertEqual(
            workflow["nodes"][0]["widgets_values"][0],
            workflow["nodes"][0]["widgets_values_named"]["loras"],
        )

    def test_single_h3_video_lora_for_image_node(self):
        workflow = {
            "nodes": [
                {
                    "id": 10,
                    "type": "H3VideoLoraForImage",
                    "inputs": [{"name": "model", "type": "MODEL", "link": 1}],
                    "outputs": [{"name": "MODEL", "type": "MODEL", "links": [2]}],
                    "widgets_values": ["h3/single.safetensors", 0.7],
                },
                {
                    "id": 11,
                    "type": "H3VideoLoraForImage",
                    "inputs": [{"name": "model", "type": "MODEL", "link": 2}],
                    "outputs": [{"name": "MODEL", "type": "MODEL", "links": [3]}],
                    "widgets_values": ["h3/zero.safetensors", 0.0],
                },
            ]
        }
        refs = analyze_workflow_models(workflow, available_models=[])
        self.assertEqual(1, len(refs))
        self.assertEqual("h3/single.safetensors", refs[0].original_path)
        self.assertEqual("loras", refs[0].category)

    def test_workflow_transfer_replace_merge_and_replace_add(self):
        initial_rows = [
            {"enabled": True, "name": "H3/old_lora.safetensors", "strength": 0.6},
        ]
        workflow = {
            "nodes": [
                {
                    "id": 29,
                    "type": "H3VideoLoraStackForImage",
                    "inputs": [{"name": "model", "type": "MODEL", "link": 1}],
                    "outputs": [{"name": "MODEL", "type": "MODEL", "links": [2]}],
                    "widgets_values": [_dump_rows(initial_rows)],
                }
            ]
        }
        refs = analyze_workflow_models(workflow, available_models=[])
        self.assertEqual(1, len(refs))

        target_ref = {
            "node_id": 29,
            "widget_index": 0,
            "category": "loras",
            "original_path": "H3/old_lora.safetensors",
            "is_top_level": True,
        }

        # Replace-add should update the existing slot (including strength/enabled) and append the second
        result = transfer_models_to_workflow(
            workflow,
            source_models=[
                {
                    "path": "H3/new_one.safetensors",
                    "category": "loras",
                    "strength": 1.25,
                    "active": True,
                    "source_index": 0,
                },
                {
                    "path": "H3/new_two.safetensors",
                    "category": "loras",
                    "strength": 0.4,
                    "active": False,
                    "source_index": 1,
                },
            ],
            target_refs=[target_ref],
            mode="replace-add",
            inventory=SimpleNamespace(model_refs=refs),
        )
        self.assertTrue(result["success"])
        self.assertTrue(result["requires_full_reload"])
        rows, _ = _load_rows(result["workflow"]["nodes"][0]["widgets_values"][0])
        self.assertEqual(
            [
                {"enabled": True, "name": "H3/new_one.safetensors", "strength": 1.25},
                {"enabled": False, "name": "H3/new_two.safetensors", "strength": 0.4},
            ],
            rows,
        )

        # Merge should append another entry onto the existing stack
        merged_refs = analyze_workflow_models(result["workflow"], available_models=[])
        merged = transfer_models_to_workflow(
            result["workflow"],
            source_models=[
                {
                    "path": "H3/merged_three.safetensors",
                    "category": "loras",
                    "strength": 0.9,
                    "active": True,
                    "source_index": 0,
                }
            ],
            target_refs=[
                {
                    "node_id": 29,
                    "widget_index": 0,
                    "category": "loras",
                    "original_path": "H3/new_one.safetensors",
                    "is_top_level": True,
                }
            ],
            mode="merge",
            inventory=SimpleNamespace(model_refs=merged_refs),
        )
        merged_rows, _ = _load_rows(merged["workflow"]["nodes"][0]["widgets_values"][0])
        self.assertEqual(3, len(merged_rows))
        self.assertEqual("H3/merged_three.safetensors", merged_rows[2]["name"])
        self.assertEqual(0.9, merged_rows[2]["strength"])


if __name__ == "__main__":
    unittest.main()
