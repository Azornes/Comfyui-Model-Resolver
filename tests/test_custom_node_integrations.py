"""Tests for custom-node integration metadata and capabilities payload."""

import asyncio
import json
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from aiohttp import web

from core.custom_nodes import get_custom_node_integrations
from core.services.directory_service import DirectoryService


class CustomNodeIntegrationsTests(unittest.TestCase):
    def test_get_custom_node_integrations_lists_all_adapters_with_urls(self):
        fake_nodes = types.SimpleNamespace(
            NODE_CLASS_MAPPINGS={
                "H3VideoLoraStackForImage": object(),
                "H3VideoLoraForImage": object(),
            }
        )
        with patch.dict(sys.modules, {"nodes": fake_nodes}):
            integrations = get_custom_node_integrations()

        by_id = {item["adapter_id"]: item for item in integrations}
        self.assertEqual(
            {
                "h3-lora-stack",
                "lora-manager",
                "rgthree-power-lora-loader",
                "smart-model-loader-nova",
            },
            set(by_id),
        )

        h3 = by_id["h3-lora-stack"]
        self.assertTrue(h3["installed"])
        self.assertTrue(h3["detection_available"])
        self.assertEqual(
            ["H3VideoLoraStackForImage", "H3VideoLoraForImage"],
            h3["installed_node_types"],
        )
        self.assertEqual(
            "https://github.com/DeepNeuralNerd/H3-Video-LoRA-Loader-for-Image",
            h3["repo_url"],
        )
        self.assertTrue(h3["supports"])
        self.assertTrue(h3["limitations"])

        sml2 = by_id["smart-model-loader-nova"]
        self.assertFalse(sml2["installed"])
        self.assertEqual(
            "https://github.com/r-vage/ComfyUI_SmartModelLoader_Nova",
            sml2["repo_url"],
        )

    def test_capabilities_endpoint_includes_custom_node_integrations(self):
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
        service = DirectoryService(context)
        response = asyncio.run(service.get_capabilities(MagicMock()))
        payload = json.loads(response.text)
        self.assertIn("custom_node_integrations", payload)
        self.assertGreaterEqual(len(payload["custom_node_integrations"]), 4)


if __name__ == "__main__":
    unittest.main()
