"""Synchronous regression tests for Wave 9 source search and metadata hardening."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.services.image_metadata_service import (
    _coerce_int_dimension,
    inspect_civitai_image,
)
from core.services.search_providers import SearchProviderRunner, SearchRequest
from core.sources import civitai, huggingface, model_list, popular
from core.type_utils import build_model_result


class Wave9SourcesAndMetadataHardeningTests(unittest.TestCase):
    def setUp(self):
        civitai.clear_search_cache()
        huggingface.clear_search_cache()

    def tearDown(self):
        civitai.clear_search_cache()
        huggingface.clear_search_cache()

    def test_brave_fallback_rejects_spoofed_hosts_and_normalizes_subfolders(self):
        brave_response = MagicMock()
        brave_response.status_code = 200
        brave_response.json.return_value = {
            "web": {
                "results": [
                    {"url": "https://evil-huggingface.co/attacker/repo"},
                    {"url": "https://huggingface.co.evil.com/attacker/repo"},
                    {"url": "https://huggingface.co/trusted-owner/trusted-repo"},
                ]
            }
        }
        with patch(
            "core.sources.huggingface.request_source_response",
            return_value=brave_response,
        ) as mock_req:
            candidates = huggingface._search_brave_for_huggingface_candidates(
                "Flux/rare_brave_model.safetensors", "brave-key-1"
            )

        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["repo"], "trusted-owner/trusted-repo")
        self.assertEqual(candidates[0]["filename"], "rare_brave_model.safetensors")
        self.assertEqual(
            mock_req.call_args.kwargs["params"]["q"],
            '"rare_brave_model.safetensors" site:huggingface.co',
        )

    def test_hf_blocks_subfoldered_ambiguous_filename_and_matches_subfoldered_brave(self):
        with patch(
            "core.sources.huggingface.request_source_response"
        ) as mock_brave, patch(
            "core.sources.huggingface.execute_provider_json_request"
        ) as mock_api:
            skipped = huggingface.search_huggingface_for_file(
                "Flux/model.safetensors",
                brave_api_key="brave-key",
                use_api_search=True,
                use_comfy_org_fallback=False,
                use_brave_fallback=True,
            )
        self.assertIsNone(skipped)
        mock_brave.assert_not_called()
        mock_api.assert_not_called()

        matched_result = build_model_result(
            "huggingface",
            name="trusted/repo",
            filename="rare_subfolder_9.safetensors",
            url="https://huggingface.co/trusted/repo/resolve/main/rare_subfolder_9.safetensors",
            download_url="https://huggingface.co/trusted/repo/resolve/main/rare_subfolder_9.safetensors",
            repo_id="trusted/repo",
            path="rare_subfolder_9.safetensors",
            match_type="exact",
        )
        with patch(
            "core.sources.huggingface._search_brave_for_huggingface_candidates",
            return_value=[
                {
                    "repo": "trusted/repo",
                    "branch": "main",
                    "filename": "rare_subfolder_9.safetensors",
                    "url": "https://huggingface.co/trusted/repo",
                }
            ],
        ), patch(
            "core.sources.huggingface._get_repo_tree",
            return_value=[{"path": "rare_subfolder_9.safetensors", "type": "file"}],
        ), patch(
            "core.sources.huggingface._find_matching_file_in_repo",
            return_value=matched_result,
        ):
            found = huggingface.search_huggingface_for_file(
                "Flux\\rare_subfolder_9.safetensors",
                brave_api_key="brave-key",
                use_api_search=False,
                use_comfy_org_fallback=False,
                use_brave_fallback=True,
            )

        self.assertIsNotNone(found)
        self.assertEqual(found.filename, "rare_subfolder_9.safetensors")

    def test_resolve_urn_coerces_string_ids_and_runner_forwards_api_key(self):
        api_payload = {
            "name": "URN String Test Model",
            "tags": ["style"],
            "modelVersions": [
                {
                    "id": 67890,
                    "name": "v1.0",
                    "baseModel": "SDXL 1.0",
                    "files": [
                        {
                            "name": "urn_string_id.safetensors",
                            "primary": True,
                            "type": "Model",
                            "sizeKB": 1024,
                            "hashes": {"SHA256": "A" * 64},
                        }
                    ],
                }
            ],
        }
        with patch(
            "core.sources.civitai.execute_provider_json_request",
            return_value=api_payload,
        ) as mock_req:
            resolved = civitai.resolve_urn("12345", "67890", api_key="secret-key")
            invalid = civitai.resolve_urn("not-an-int", "67890")
            bool_id = civitai.resolve_urn(True, 67890)

        self.assertIsNotNone(resolved)
        self.assertEqual(resolved["expected_filename"], "urn_string_id.safetensors")
        self.assertEqual(mock_req.call_args.kwargs["api_key"], "secret-key")
        self.assertIsNone(invalid)
        self.assertIsNone(bool_id)

        owner = SimpleNamespace(
            CivArchiveSearchError=Exception,
            logger=MagicMock(),
            search_tracker=MagicMock(),
            format_log_fields=MagicMock(return_value="ids=12345@67890"),
            resolve_urn=MagicMock(return_value=resolved),
            get_civitai_download_url=MagicMock(
                return_value="https://civitai.com/api/download/models/67890"
            ),
            build_model_result=MagicMock(side_effect=build_model_result),
            log_search_result=MagicMock(),
        )
        owner.search_tracker.is_cancelled.return_value = False
        owner.search_tracker.is_model_skipped.return_value = False
        runner = SearchProviderRunner(owner)
        req = SearchRequest.from_mapping(
            {
                "filename": "urn:air:sdxl:lora:civitai:12345@67890",
                "category": "loras",
                "is_urn": True,
                "model_id": "12345",
                "version_id": "67890",
                "civitai_key": "secret-key",
                "sources": ["civitai"],
            }
        )
        res, found = runner.search_civitai_source_task(req)
        self.assertTrue(found)
        self.assertEqual(res["civitai"].filename, "urn_string_id.safetensors")
        owner.resolve_urn.assert_called_once_with(
            "12345",
            "67890",
            api_key="secret-key",
        )

    def test_model_list_and_popular_normalize_subfolders_and_block_short_stems(self):
        sample_models = [
            {
                "name": "SDXL Base",
                "filename": "sd_xl_base_1.0.safetensors",
                "url": "https://huggingface.co/stabilityai/sdxl/resolve/main/sd_xl_base_1.0.safetensors",
                "type": "checkpoint",
                "save_path": "checkpoints",
            },
            {
                "name": "Stable Cascade VAE",
                "filename": "effnet_encoder.safetensors",
                "url": "https://huggingface.co/stabilityai/stable-cascade/resolve/main/effnet_encoder.safetensors",
                "type": "VAE",
                "save_path": "vae/Stable-Cascade",
            },
        ]
        with patch("core.sources.model_list._load_model_list", return_value=sample_models):
            sub_unix = model_list.search_model_list("SDXL/sd_xl_base_1.0.safetensors")
            sub_win = model_list.search_model_list("SDXL\\sd_xl_base_1.0.safetensors")
            dotfile = model_list.search_model_list(".safetensors")
            one_char = model_list.search_model_list("a.safetensors")

        self.assertIsNotNone(sub_unix)
        self.assertEqual(sub_unix.match_type, "exact")
        self.assertIsNotNone(sub_win)
        self.assertEqual(sub_win.match_type, "exact")
        self.assertIsNone(dotfile)
        self.assertIsNone(one_char)

        sample_popular = {
            "ae.safetensors": {
                "url": "https://huggingface.co/black-forest-labs/FLUX.1-dev/resolve/main/ae.safetensors",
                "type": "vae",
                "directory": "vae",
                "source": "comfyui_manager_model_list",
                "repo_id": "black-forest-labs/FLUX.1-dev",
            }
        }
        with patch("core.sources.popular._load_popular_models", return_value=sample_popular), patch(
            "core.sources.popular._load_model_aliases", return_value={}
        ):
            pop_unix = popular.get_popular_model_url("Flux/ae.safetensors")
            pop_win = popular.get_popular_model_url("Flux\\ae.safetensors")
            pop_search = popular.search_popular_models("ae.safetensors")

            owner = SimpleNamespace(
                logger=MagicMock(),
                search_tracker=MagicMock(),
                format_log_fields=MagicMock(return_value="file=Flux/ae.safetensors"),
                build_model_result=build_model_result,
                get_popular_model_url=popular.get_popular_model_url,
                search_model_list=MagicMock(return_value=None),
                log_search_result=MagicMock(),
            )
            owner.search_tracker.is_cancelled.return_value = False
            owner.search_tracker.is_model_skipped.return_value = False
            runner = SearchProviderRunner(owner)
            local_res, local_found = runner.search_local_sources(
                SearchRequest.from_mapping(
                    {
                        "filename": "Flux/ae.safetensors",
                        "category": "vae",
                        "sources": ["local"],
                    }
                )
            )

        self.assertIsNotNone(pop_unix)
        self.assertEqual(pop_unix.filename, "ae.safetensors")
        self.assertIsNotNone(pop_win)
        self.assertEqual(pop_win.filename, "ae.safetensors")
        self.assertEqual(len(pop_search), 1)
        self.assertEqual(pop_search[0].source, "popular")
        self.assertEqual(pop_search[0].extra_value("catalog_source"), "comfyui_manager_model_list")
        self.assertTrue(local_found)
        self.assertEqual(local_res["popular"].source, "popular")
        self.assertEqual(local_res["popular"].extra_value("catalog_source"), "comfyui_manager_model_list")

    def test_civitai_image_handles_malformed_dimensions(self):
        self.assertEqual(_coerce_int_dimension("1024px"), 0)
        self.assertEqual(_coerce_int_dimension("auto"), 0)
        self.assertEqual(_coerce_int_dimension(True), 0)
        self.assertEqual(_coerce_int_dimension(-10), 0)
        self.assertEqual(_coerce_int_dimension("768"), 768)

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
                                            "name": "weird_dims.png",
                                            "mimeType": "image/png",
                                            "width": "1024px",
                                            "height": "auto",
                                        }
                                    },
                                },
                                {
                                    "queryKey": [["image", "getGenerationData"], {}],
                                    "state": {
                                        "data": {
                                            "meta": {
                                                "prompt": "cinematic landscape",
                                                "negativePrompt": "blurry",
                                            },
                                            "resources": [],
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
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = html
        with patch(
            "core.services.image_metadata_service.request_source_response",
            return_value=mock_resp,
        ):
            result = inspect_civitai_image(999151)

        self.assertEqual(result["image"]["width"], 0)
        self.assertEqual(result["image"]["height"], 0)
        self.assertEqual(result["image"]["format"], "PNG")
        self.assertIn("cinematic landscape", result["metadata"]["parameters"])


if __name__ == "__main__":
    unittest.main()
