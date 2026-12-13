import asyncio
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import web

from core.download.api import context as downloader
from core.download.aria2_backend import delete_badsha_download
from core.routes.context import RouteContext
from core.services.directory_service import DirectoryService
from core.services.download_service import DownloadService
from core.services.hash_service import HashService
from core.services.image_metadata_service import inspect_civitai_image
from core.services.placement_service import PlacementService


class BadshaSecurityAndRouteValidationTests(unittest.TestCase):
    def test_download_context_exposes_configured_model_root_checks(self):
        self.assertTrue(callable(getattr(downloader, "is_path_in_configured_model_roots", None)))
        self.assertTrue(callable(getattr(downloader, "get_configured_model_roots", None)))

    def test_delete_badsha_rejects_temp_prefix_bypass_and_enforces_configured_roots(self):
        real_tmp = os.path.realpath(os.path.abspath(tempfile.gettempdir()))
        sibling_prefix_path = f"{real_tmp}_prefix_bypass/evil.safetensors.badsha"

        with patch.object(downloader, "is_path_in_configured_model_roots", return_value=False), \
             patch.object(downloader, "get_configured_model_roots", return_value=[]):
            result = delete_badsha_download(path=sibling_prefix_path, dependencies=downloader)

        self.assertFalse(result["success"])
        self.assertIn("outside configured model directories", result["error"].lower())

        # When model roots ARE configured, arbitrary files in /tmp must also be rejected.
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_bad = os.path.join(temp_dir, "outside_root.safetensors.badsha")
            with open(tmp_bad, "wb") as handle:
                handle.write(b"outside")

            with patch.object(downloader, "is_path_in_configured_model_roots", return_value=False), \
                 patch.object(downloader, "get_configured_model_roots", return_value=["/configured/models/loras"]):
                rejected = delete_badsha_download(path=tmp_bad, dependencies=downloader)

            self.assertFalse(rejected["success"])
            self.assertIn("outside configured model directories", rejected["error"].lower())
            self.assertTrue(os.path.isfile(tmp_bad))

    def test_delete_badsha_rejects_symlink_to_non_badsha_and_outside_root(self):
        with tempfile.TemporaryDirectory() as model_root, tempfile.TemporaryDirectory() as outside_dir:
            real_model = os.path.join(model_root, "healthy.safetensors")
            with open(real_model, "wb") as handle:
                handle.write(b"healthy-model-bytes")

            link_to_model = os.path.join(model_root, "trick.safetensors.badsha")
            os.symlink(real_model, link_to_model)

            outside_bad = os.path.join(outside_dir, "secret.safetensors.badsha")
            with open(outside_bad, "wb") as handle:
                handle.write(b"outside-badsha")
            link_to_outside = os.path.join(model_root, "escape.safetensors.badsha")
            os.symlink(outside_bad, link_to_outside)

            def check_in_root(path_value):
                return downloader.is_path_within(path_value, model_root)

            with patch.object(downloader, "is_path_in_configured_model_roots", side_effect=check_in_root), \
                 patch.object(downloader, "get_configured_model_roots", return_value=[model_root]):
                res_non_badsha = delete_badsha_download(path=link_to_model, dependencies=downloader)
                res_outside = delete_badsha_download(path=link_to_outside, dependencies=downloader)

            self.assertFalse(res_non_badsha["success"])
            self.assertIn(".badsha", res_non_badsha["error"].lower())
            self.assertTrue(os.path.isfile(real_model))

            self.assertFalse(res_outside["success"])
            self.assertIn("outside configured model directories", res_outside["error"].lower())
            self.assertTrue(os.path.isfile(outside_bad))

    def test_delete_bad_download_route_rejects_non_string_path(self):
        service = object.__new__(DownloadService)
        service.web = web
        service.delete_badsha_download_fn = MagicMock(return_value={"success": True})

        for bad_payload in ({"path": 123}, {"bad_path": ["a.badsha"]}, {"path": {"nested": True}}):
            req = SimpleNamespace(
                match_info={"download_id": "dl-1"},
                can_read_body=True,
                json=AsyncMock(return_value=bad_payload),
            )
            resp = asyncio.run(service.delete_bad_download(req))
            self.assertEqual(resp.status, 400)
            body = json.loads(resp.text)
            self.assertFalse(body["success"])
            self.assertIn("must be a string", body["error"].lower())

        service.delete_badsha_download_fn.assert_not_called()

    def test_calculate_file_hash_offloads_hashing_and_metadata_to_thread(self):
        recorded_calls = []

        async def fake_to_thread(fn, *args, **kwargs):
            recorded_calls.append(fn.__name__)
            return fn(*args, **kwargs)

        service = object.__new__(HashService)
        service.asyncio = SimpleNamespace(to_thread=fake_to_thread)
        service.web = web
        service._get_validated_hash_file_request = AsyncMock(return_value=("/models/demo.safetensors", None))
        service.calculate_sha256_with_progress = MagicMock(return_value=("a" * 64, "file"))
        service.calculate_sha256_with_progress.__name__ = "calculate_sha256_with_progress"
        service.write_calculated_hash_metadata = MagicMock(
            return_value=("/models/demo.safetensors.modelresolver.json", True)
        )
        service.write_calculated_hash_metadata.__name__ = "write_calculated_hash_metadata"

        resp = asyncio.run(service.calculate_file_hash(SimpleNamespace()))
        self.assertEqual(resp.status, 200)
        body = json.loads(resp.text)
        self.assertTrue(body["success"])
        self.assertEqual(body["sha256"], "a" * 64)
        self.assertEqual(
            recorded_calls,
            ["calculate_sha256_with_progress", "write_calculated_hash_metadata"],
        )

    def test_inspect_civitai_image_handles_backslash_lora_filenames_without_regex_crash(self):
        next_data = {
            "props": {
                "pageProps": {
                    "trpcState": {
                        "json": {
                            "queries": [
                                {
                                    "queryKey": [["image", "get"], {}],
                                    "state": {
                                        "data": {
                                            "name": "sample.png",
                                            "mimeType": "image/png",
                                            "width": 512,
                                            "height": 512,
                                        }
                                    },
                                },
                                {
                                    "queryKey": [["image", "getGenerationData"], {}],
                                    "state": {
                                        "data": {
                                            "meta": {
                                                "prompt": "portrait <lora:Gothic Style:0.8> <lora:123456:0.5>",
                                                "negativePrompt": "blurry",
                                            },
                                            "resources": [
                                                {
                                                    "type": "lora",
                                                    "modelName": "Gothic Style",
                                                    "modelId": 111,
                                                    "modelVersionId": 222,
                                                    "strength": 0.8,
                                                },
                                                {
                                                    "type": "lora",
                                                    "modelName": "Detail Pack",
                                                    "modelId": 123456,
                                                    "modelVersionId": 333,
                                                    "strength": 0.5,
                                                },
                                            ],
                                        }
                                    },
                                },
                            ]
                        }
                    }
                }
            }
        }
        html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(next_data)}</script></html>'
        mock_response = SimpleNamespace(status_code=200, text=html)

        def fake_resolve(resources, api_key=None):
            for res in resources:
                if res.get("model_version_id") == 222:
                    res["filename"] = r"anime\gothic_style.safetensors"
                    res["model_name"] = "Gothic Style"
                elif res.get("model_version_id") == 333:
                    res["filename"] = r"pack\1_detail.safetensors"
                    res["model_name"] = "Detail Pack"
            return resources

        with patch("core.services.image_metadata_service.request_source_response", return_value=mock_response), \
             patch("core.services.image_metadata_service.resolve_civitai_resource_filenames", side_effect=fake_resolve):
            result = inspect_civitai_image(987654)

        self.assertEqual(
            result["civitai_metadata"]["prompt"],
            r"portrait <lora:anime\gothic_style:0.8> <lora:pack\1_detail:0.5>",
        )

    def test_placement_check_rejects_invalid_include_works_anyway_and_all(self):
        context = MagicMock(spec=RouteContext)
        context.require.side_effect = lambda key: {"asyncio": asyncio, "web": web}.get(key)
        service = PlacementService(context)

        for query in ({"include_works_anyway": "maybe"}, {"all": "not-a-bool"}):
            req = SimpleNamespace(query=query)
            resp = asyncio.run(service.check_placement(req))
            self.assertEqual(resp.status, 400)
            body = json.loads(resp.text)
            self.assertIn("must be a boolean", body["error"].lower())

    def test_inspect_custom_node_rejects_non_string_node_type(self):
        service = object.__new__(DirectoryService)
        service.web = web

        for bad_payload in ({"node_type": 123}, {"node_type": ["CheckpointLoaderSimple"]}, {"node_type": {"a": 1}}):
            req = SimpleNamespace(
                can_read_body=True,
                json=AsyncMock(return_value=bad_payload),
            )
            resp = asyncio.run(service.inspect_custom_node_endpoint(req))
            self.assertEqual(resp.status, 400)
            body = json.loads(resp.text)
            self.assertIn("must be a string", body["error"].lower())


if __name__ == "__main__":
    unittest.main()
