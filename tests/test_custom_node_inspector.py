"""Tests for runtime custom-node inspection and request report generation."""

import asyncio
import json
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import web

from core.custom_nodes import inspect_custom_node, list_installed_custom_nodes
from core.services.directory_service import DirectoryService


def _make_directory_service():
    context = MagicMock()
    context.require.side_effect = lambda key: {
        "web": web,
        "self": MagicMock(),
        "is_civarchive_available": lambda: False,
        "is_lora_manager_archive_available": lambda: False,
        "get_model_files": lambda: [],
        "load_resolver_settings": lambda: {},
        "save_resolver_settings": lambda _s: None,
        "normalize_download_category": lambda c: c,
        "get_category_folder_keys": lambda c: [c],
        "get_download_directory": lambda _c: "",
    }.get(key, MagicMock())
    return DirectoryService(context)


class CustomNodeInspectorTests(unittest.TestCase):
    def test_inspect_legacy_custom_node_collects_sanitized_metadata(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pkg_dir = os.path.join(tmpdir, "sample-lora-pack")
            git_dir = os.path.join(pkg_dir, ".git")
            web_dir = os.path.join(pkg_dir, "web")
            os.makedirs(git_dir, exist_ok=True)
            os.makedirs(web_dir, exist_ok=True)

            with open(os.path.join(git_dir, "config"), "w", encoding="utf-8") as handle:
                handle.write(
                    '[remote "origin"]\n'
                    '\turl = https://user:secret_token@github.com/ExampleOrg/sample-lora-pack.git\n'
                )

            with open(os.path.join(web_dir, "widget.js"), "w", encoding="utf-8") as handle:
                handle.write(
                    "node.addDOMWidget('loras', 'div', el);\n"
                    "nodeType.prototype.onConfigure = function() { this.setDirtyCanvas(true); };\n"
                    "w.callback = () => {};\n"
                )

            node_file = os.path.join(pkg_dir, "nodes.py")
            with open(node_file, "w", encoding="utf-8") as handle:
                handle.write(
                    "class SampleCustomLoraLoader:\n"
                    "    CATEGORY = 'loaders/lora'\n"
                    "    @classmethod\n"
                    "    def INPUT_TYPES(cls):\n"
                    "        return {\n"
                    "            'required': {\n"
                    "                'lora_name': (folder_paths.get_filename_list('loras'),),\n"
                    "                'strength': ('FLOAT', {'default': 1.0}),\n"
                    "            }\n"
                    "        }\n"
                )

            fake_folder_paths = types.SimpleNamespace(
                get_filename_list=lambda _folder: [
                    "a.safetensors",
                    "b.safetensors",
                    "c.safetensors",
                    "d.safetensors",
                    "e.safetensors",
                    "f.safetensors",
                ]
            )
            namespace = {"folder_paths": fake_folder_paths}
            with open(node_file, encoding="utf-8") as handle:
                exec(compile(handle.read(), node_file, "exec"), namespace)
            node_cls = namespace["SampleCustomLoraLoader"]
            node_cls.__module__ = "sample_custom_nodes"

            fake_module = types.ModuleType("sample_custom_nodes")
            fake_module.__file__ = node_file
            fake_nodes = types.SimpleNamespace(
                NODE_CLASS_MAPPINGS={"SampleCustomLoraLoader": node_cls},
                NODE_DISPLAY_NAME_MAPPINGS={"SampleCustomLoraLoader": "Sample Custom LoRA Loader"},
            )

            with (
                patch.dict(sys.modules, {"nodes": fake_nodes, "sample_custom_nodes": fake_module}),
                patch("inspect.getsourcefile", return_value=node_file),
            ):
                listed = list_installed_custom_nodes(custom_nodes_dirs=[tmpdir])
                self.assertEqual(1, len(listed))
                self.assertEqual("SampleCustomLoraLoader", listed[0]["node_type"])
                self.assertEqual("sample-lora-pack", listed[0]["package_name"])
                self.assertTrue(listed[0]["is_custom_node"])

                report = inspect_custom_node(
                    "SampleCustomLoraLoader",
                    sample_node={
                        "id": 7,
                        "type": "SampleCustomLoraLoader",
                        "title": "Sample Custom LoRA Loader",
                        "widgets_values": ["a.safetensors", 1.0],
                        "_secret_runtime_blob": "should-be-stripped",
                    },
                    custom_nodes_dirs=[tmpdir],
                )

        self.assertEqual("SampleCustomLoraLoader", report["node_type"])
        self.assertEqual("Sample Custom LoRA Loader", report["display_name"])
        self.assertEqual("sample-lora-pack", report["package_name"])
        self.assertEqual(
            "https://github.com/ExampleOrg/sample-lora-pack",
            report["repo_url"],
        )
        self.assertNotIn("secret_token", report["repo_url"])
        self.assertEqual("v1_input_types", report["api_style"])
        self.assertEqual(
            5,
            len(report["schema"]["inputs"]["required"]["lora_name"]["sample_options"]),
        )
        self.assertEqual(
            6,
            report["schema"]["inputs"]["required"]["lora_name"]["options_count"],
        )
        self.assertEqual(["web/widget.js"], report["js_files"])
        self.assertTrue(report["js_indicators"]["uses_dom_widget"])
        self.assertTrue(report["js_indicators"]["uses_on_configure"])
        self.assertTrue(report["js_indicators"]["uses_set_dirty_canvas"])
        self.assertTrue(report["js_indicators"]["uses_widget_callback"])
        self.assertTrue(report["ast_scanner_hints"])
        self.assertIn("widgets_values", report["sample_node"])
        self.assertNotIn("_secret_runtime_blob", report["sample_node"])
        self.assertIn(".agents/skills/integrate-custom-node/SKILL.md", report["agent_prompt"])
        self.assertEqual(
            "[Node Support]: Sample Custom LoRA Loader (SampleCustomLoraLoader)",
            report["issue_fields"]["title"],
        )
        self.assertEqual(
            "https://github.com/ExampleOrg/sample-lora-pack",
            report["issue_fields"]["package_repo"],
        )

    def test_inspect_v3_node_and_pyproject_repo_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pkg_dir = os.path.join(tmpdir, "v3-pack")
            os.makedirs(pkg_dir, exist_ok=True)
            with open(os.path.join(pkg_dir, "pyproject.toml"), "w", encoding="utf-8") as handle:
                handle.write('[project]\nname = "v3-pack"\nRepository = "https://github.com/Example/v3-pack.git"\n')

            node_file = os.path.join(pkg_dir, "v3_nodes.py")
            with open(node_file, "w", encoding="utf-8") as handle:
                handle.write("# v3 placeholder\n")

            class FakeComboInput:
                def __init__(self, name):
                    self.id = name
                    self.options = ["x.safetensors", "y.safetensors"]

            class FakeV3Node:
                CATEGORY = "loaders"

                @classmethod
                def define_schema(cls):
                    return types.SimpleNamespace(
                        display_name="V3 Loader",
                        category="loaders",
                        inputs=[FakeComboInput("lora_name")],
                    )

            fake_nodes = types.SimpleNamespace(
                NODE_CLASS_MAPPINGS={"V3Loader": FakeV3Node},
                NODE_DISPLAY_NAME_MAPPINGS={},
            )
            with (
                patch.dict(sys.modules, {"nodes": fake_nodes}),
                patch("inspect.getsourcefile", return_value=node_file),
            ):
                report = inspect_custom_node("V3Loader", custom_nodes_dirs=[tmpdir])

        self.assertEqual("v3_define_schema", report["api_style"])
        self.assertEqual("https://github.com/Example/v3-pack", report["repo_url"])
        self.assertEqual("lora_name", report["schema"]["inputs"][0]["name"])
        self.assertEqual(2, report["schema"]["inputs"][0]["options_count"])

    def test_directory_service_endpoints_validate_and_return_payloads(self):
        service = _make_directory_service()

        with patch(
            "core.custom_nodes.list_installed_custom_nodes",
            return_value=[{"node_type": "TestNode", "display_name": "Test Node"}],
        ):
            list_response = asyncio.run(service.get_installed_custom_nodes(MagicMock()))
        self.assertEqual(200, list_response.status)
        self.assertEqual(
            {"nodes": [{"node_type": "TestNode", "display_name": "Test Node"}]},
            json.loads(list_response.text),
        )

        bad_missing_req = MagicMock()
        bad_missing_req.json = AsyncMock(return_value={"node_type": "  "})
        bad_missing_resp = asyncio.run(service.inspect_custom_node_endpoint(bad_missing_req))
        self.assertEqual(400, bad_missing_resp.status)

        bad_sample_req = MagicMock()
        bad_sample_req.json = AsyncMock(
            return_value={"node_type": "TestNode", "sample_node": ["not", "dict"]}
        )
        bad_sample_resp = asyncio.run(service.inspect_custom_node_endpoint(bad_sample_req))
        self.assertEqual(400, bad_sample_resp.status)

        good_req = MagicMock()
        good_req.json = AsyncMock(
            return_value={"node_type": "TestNode", "sample_node": {"id": 1, "type": "TestNode"}}
        )
        with patch(
            "core.custom_nodes.inspect_custom_node",
            return_value={"node_type": "TestNode", "display_name": "Test Node"},
        ) as inspect_mock:
            good_resp = asyncio.run(service.inspect_custom_node_endpoint(good_req))
        self.assertEqual(200, good_resp.status)
        self.assertEqual({"node_type": "TestNode", "display_name": "Test Node"}, json.loads(good_resp.text))
        inspect_mock.assert_called_once_with("TestNode", {"id": 1, "type": "TestNode"})


if __name__ == "__main__":
    unittest.main()
