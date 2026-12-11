import os
import tempfile
import unittest

from core.exporter import (
    build_model_links_markdown,
    compute_sha256,
    is_inside_model_dirs,
    strip_secrets,
)
from core.download.directories import get_download_directory
from core.downloader import download_model
from core.sources.huggingface import parse_huggingface_url


class ExporterTests(unittest.TestCase):

    def test_strip_secrets(self):
        url = "https://huggingface.co/repo/model.safetensors?token=secret123&keep=yes"
        self.assertEqual(
            strip_secrets(url),
            "https://huggingface.co/repo/model.safetensors?keep=yes",
        )
        url_civ = "https://civitai.com/api/download/models/123?token=civkey&foo=bar"
        self.assertEqual(
            strip_secrets(url_civ),
            "https://civitai.com/api/download/models/123?foo=bar",
        )
        self.assertEqual(strip_secrets(""), "")
        self.assertEqual(strip_secrets("not-a-url"), "not-a-url")

    def test_build_model_links_markdown(self):
        models = [
            {
                "name": "flux1-dev.safetensors",
                "directory": "diffusion_models",
                "url": "https://huggingface.co/black-forest-labs/FLUX.1-dev/resolve/main/flux1-dev.safetensors?token=secret",
            },
            {
                "name": "loras/my_style.safetensors",
                "directory": "loras",
                "url": "",
            },
        ]
        markdown = build_model_links_markdown(models)
        self.assertIn("## Model links", markdown)
        self.assertIn("**diffusion_models**", markdown)
        self.assertIn("[flux1-dev.safetensors](https://huggingface.co/black-forest-labs/FLUX.1-dev/resolve/main/flux1-dev.safetensors)", markdown)
        self.assertNotIn("token=secret", markdown)
        self.assertIn("- my_style.safetensors (no public link)", markdown)
        self.assertIn("## Model storage location", markdown)
        self.assertIn("📂 diffusion_models/", markdown)
        self.assertIn("flux1-dev.safetensors", markdown)

    def test_build_model_links_markdown_includes_alternative_urls(self):
        models = [
            {
                "name": "MINIMAXH3/minimax_h3_image_pruned_int8_convrot.safetensors",
                "directory": "diffusion_models",
                "url": "https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors",
                "alternative_urls": [
                    {
                        "url": "https://huggingface.co/wangpj/H3-image-comfy/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors?token=secret",
                        "label": "CivArchive · saved metadata",
                    },
                    # Duplicate of primary URL should be ignored
                    {
                        "url": "https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors",
                        "label": "from workflow",
                    },
                ],
            }
        ]
        markdown = build_model_links_markdown(models)
        self.assertIn(
            "[minimax_h3_image_pruned_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors) (alt: [CivArchive · saved metadata](https://huggingface.co/wangpj/H3-image-comfy/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors))",
            markdown,
        )
        self.assertNotIn("token=secret", markdown)

    def test_lookup_export_links_collects_multiple_sources_in_alternatives(self):
        import json
        from unittest.mock import patch
        from core.exporter import lookup_export_links

        with tempfile.TemporaryDirectory() as tmp:
            model_path = os.path.join(tmp, "model.safetensors")
            with open(model_path, "wb") as f:
                f.write(b"abc")
            sidecar_path = os.path.join(tmp, "model.metadata.json")
            with open(sidecar_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "source": "civarchive",
                        "url_source": "civarchive_metadata",
                        "download_url": "https://huggingface.co/wangpj/H3-image-comfy/resolve/main/model.safetensors",
                    },
                    f,
                )

            with patch("core.exporter.is_inside_model_dirs", return_value=True):
                results = lookup_export_links(
                    [
                        {
                            "filename": "model.safetensors",
                            "category": "diffusion_models",
                            "existing_url": "https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/model.safetensors",
                            "full_path": model_path,
                        }
                    ]
                )

        self.assertEqual(len(results), 1)
        alts = results[0]["alternatives"]
        self.assertEqual(len(alts), 2)
        self.assertEqual(alts[0]["url_source"], "workflow")
        self.assertEqual(alts[1]["url_source"], "civarchive_metadata")

    def test_compute_sha256(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"model-resolver-test-data")
            f_path = f.name
        try:
            h = compute_sha256(f_path)
            self.assertEqual(len(h), 64)
            # Second call hits cache
            self.assertEqual(compute_sha256(f_path), h)
        finally:
            if os.path.exists(f_path):
                os.remove(f_path)

    def test_is_inside_model_dirs_rejects_nonexistent_or_arbitrary(self):
        self.assertFalse(is_inside_model_dirs(""))
        self.assertFalse(is_inside_model_dirs("C:/nonexistent_file_xyz.safetensors"))


class SecurityAndHfTests(unittest.TestCase):

    def test_blocked_download_folders(self):
        self.assertIsNone(get_download_directory("custom_nodes"))
        self.assertIsNone(get_download_directory("configs"))
        self.assertIsNone(get_download_directory("CUSTOM_NODES"))

    def test_download_model_rejects_path_traversal(self):
        res = download_model(
            url="https://example.com/test.safetensors",
            filename="malicious.safetensors",
            category="checkpoints",
            subfolder="../evil",
        )
        self.assertFalse(res["success"])
        self.assertIn("Invalid file name", res["error"])

        res_drive = download_model(
            url="https://example.com/test.safetensors",
            filename="malicious.safetensors",
            category="checkpoints",
            subfolder="C:/evil",
        )
        self.assertFalse(res_drive["success"])
        self.assertIn("Invalid file name", res_drive["error"])

    def test_parse_hf_url_supports_hf_co_and_unquote(self):
        ref = parse_huggingface_url(
            "https://hf.co/black-forest-labs/FLUX.1-dev/resolve/main/flux1-dev.safetensors"
        )
        self.assertIsNotNone(ref)
        self.assertEqual(ref.repo, "black-forest-labs/FLUX.1-dev")
        self.assertEqual(ref.filename, "flux1-dev.safetensors")
        self.assertEqual(ref.branch, "main")

        ref_quoted = parse_huggingface_url(
            "https://huggingface.co/user/repo%20name/resolve/main/my%20model.safetensors"
        )
        self.assertIsNotNone(ref_quoted)
        self.assertEqual(ref_quoted.repo, "user/repo name")
        self.assertEqual(ref_quoted.filename, "my model.safetensors")


class SidecarAndWorkflowLinkSyncTests(unittest.TestCase):

    def test_lookup_export_links_reads_sidecar_url_and_strips_secrets(self):
        import json
        from unittest.mock import patch
        from core.exporter import lookup_export_links

        with tempfile.TemporaryDirectory() as tmp:
            model_path = os.path.join(tmp, "my_lora.safetensors")
            with open(model_path, "wb") as f:
                f.write(b"abc")
            sidecar_path = os.path.join(tmp, "my_lora.metadata.json")
            with open(sidecar_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "source": "civitai",
                        "download_url": "https://civitai.com/api/download/models/999?token=secret123",
                        "sha256": "a" * 64,
                        "size": 3,
                    },
                    f,
                )

            with patch("core.exporter.is_inside_model_dirs", return_value=True):
                results = lookup_export_links(
                    [
                        {
                            "filename": "my_lora.safetensors",
                            "category": "loras",
                            "full_path": model_path,
                        }
                    ]
                )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["url"], "https://civitai.com/api/download/models/999")
        self.assertEqual(results[0]["source"], "civitai")
        self.assertEqual(results[0]["url_source"], "civitai_metadata")
        self.assertEqual(results[0]["match_type"], "metadata")

    def test_lookup_export_links_uses_sidecar_sha256_when_no_url_in_sidecar(self):
        import json
        from unittest.mock import patch
        from core.exporter import lookup_export_links

        with tempfile.TemporaryDirectory() as tmp:
            model_path = os.path.join(tmp, "only_hash.safetensors")
            with open(model_path, "wb") as f:
                f.write(b"abcd")
            sidecar_path = os.path.join(tmp, "only_hash.metadata.json")
            with open(sidecar_path, "w", encoding="utf-8") as f:
                json.dump({"sha256": "b" * 64, "size": 4, "hash_status": "completed"}, f)

            fake_match = unittest.mock.MagicMock(
                download_url="https://huggingface.co/org/repo/resolve/main/only_hash.safetensors",
                url="",
            )
            with patch("core.exporter.is_inside_model_dirs", return_value=True), patch(
                "core.sources.civitai.search_civitai_for_file", return_value=None
            ), patch(
                "core.sources.civarchive.search_civarchive_for_file", return_value=None
            ), patch(
                "core.sources.huggingface.search_huggingface_for_file",
                return_value=fake_match,
            ) as hf_mock:
                results = lookup_export_links(
                    [
                        {
                            "filename": "only_hash.safetensors",
                            "category": "checkpoints",
                            "full_path": model_path,
                        }
                    ]
                )

        hf_mock.assert_called_once_with("only_hash.safetensors", sha256="b" * 64)
        self.assertEqual(
            results[0]["url"],
            "https://huggingface.co/org/repo/resolve/main/only_hash.safetensors",
        )
        self.assertEqual(results[0]["url_source"], "hf_hash")

    def test_sync_workflow_node_model_links_updates_and_cleans_stale_entries(self):
        import json
        from core.contracts import Resolution
        from core.workflow_updater import sync_workflow_node_model_links

        with tempfile.TemporaryDirectory() as tmp:
            model_path = os.path.join(tmp, "new_model.safetensors")
            with open(model_path, "wb") as f:
                f.write(b"xyz")
            sidecar_path = os.path.join(tmp, "new_model.metadata.json")
            with open(sidecar_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "source": "huggingface",
                        "download_url": "https://huggingface.co/org/repo/resolve/main/new_model.safetensors?token=abc",
                    },
                    f,
                )

            workflow = {
                "nodes": [
                    {
                        "id": 10,
                        "type": "CheckpointLoaderSimple",
                        "widgets_values": ["new_model.safetensors"],
                        "properties": {
                            "models": [
                                {
                                    "name": "missing_old.safetensors",
                                    "url": "https://example.com/old.safetensors",
                                    "directory": "checkpoints",
                                },
                                {
                                    "name": "other_model.safetensors",
                                    "url": "https://example.com/other.safetensors",
                                    "directory": "checkpoints",
                                },
                            ]
                        },
                    }
                ]
            }
            resolution = Resolution.from_mapping(
                {
                    "node_id": 10,
                    "widget_index": 0,
                    "original_path": "missing_old.safetensors",
                    "resolved_path": model_path,
                    "category": "checkpoints",
                    "resolved_model": {
                        "path": model_path,
                        "filename": "new_model.safetensors",
                        "relative_path": "new_model.safetensors",
                        "category": "checkpoints",
                    },
                }
            )

            sync_workflow_node_model_links(workflow, [resolution])

        models_prop = workflow["nodes"][0]["properties"]["models"]
        names = [m["name"] for m in models_prop]
        self.assertNotIn("missing_old.safetensors", names)
        self.assertIn("other_model.safetensors", names)
        added = next(m for m in models_prop if m["name"] == "new_model.safetensors")
        self.assertEqual(
            added["url"],
            "https://huggingface.co/org/repo/resolve/main/new_model.safetensors",
        )
        self.assertEqual(added["directory"], "checkpoints")

    def test_sync_workflow_node_model_links_prefers_replacement_sidecar_over_stale_workflow_url(self):
        import json
        from core.contracts import Resolution
        from core.workflow_updater import sync_workflow_node_model_links

        with tempfile.TemporaryDirectory() as tmp:
            with_sidecar_path = os.path.join(tmp, "replacement_with_sidecar.safetensors")
            with open(with_sidecar_path, "wb") as f:
                f.write(b"abc")
            with open(os.path.join(tmp, "replacement_with_sidecar.metadata.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "source": "civitai",
                        "download_url": "https://civitai.com/api/download/models/999?token=SECRET&type=Model",
                    },
                    f,
                )

            no_sidecar_path = os.path.join(tmp, "replacement_no_sidecar.safetensors")
            with open(no_sidecar_path, "wb") as f:
                f.write(b"def")

            workflow = {
                "nodes": [
                    {
                        "id": 1,
                        "type": "LoraLoader",
                        "widgets_values": ["replacement_with_sidecar.safetensors", 1.0, 1.0],
                        "properties": {
                            "models": [
                                {
                                    "name": "stale_old_a.safetensors",
                                    "url": "https://example.com/stale-a",
                                    "directory": "loras",
                                }
                            ]
                        },
                    },
                    {
                        "id": 2,
                        "type": "LoraLoader",
                        "widgets_values": ["replacement_no_sidecar.safetensors", 1.0, 1.0],
                        "properties": {
                            "models": [
                                {
                                    "name": "stale_old_b.safetensors",
                                    "url": "https://example.com/stale-b",
                                    "directory": "loras",
                                }
                            ]
                        },
                    },
                ]
            }

            resolutions = [
                Resolution.from_mapping(
                    {
                        "node_id": 1,
                        "widget_index": 0,
                        "original_path": "stale_old_a.safetensors",
                        "workflow_url": "https://example.com/stale-a",
                        "resolved_path": with_sidecar_path,
                        "category": "loras",
                        "resolved_model": {
                            "path": with_sidecar_path,
                            "filename": "replacement_with_sidecar.safetensors",
                            "relative_path": "replacement_with_sidecar.safetensors",
                            "category": "loras",
                            "base_directory": tmp,
                        },
                    }
                ),
                Resolution.from_mapping(
                    {
                        "node_id": 2,
                        "widget_index": 0,
                        "original_path": "stale_old_b.safetensors",
                        "workflow_url": "https://example.com/stale-b",
                        "resolved_path": no_sidecar_path,
                        "category": "loras",
                        "resolved_model": {
                            "path": no_sidecar_path,
                            "filename": "replacement_no_sidecar.safetensors",
                            "relative_path": "replacement_no_sidecar.safetensors",
                            "category": "loras",
                            "base_directory": tmp,
                        },
                    }
                ),
            ]

            sync_workflow_node_model_links(workflow, resolutions)

        node1_models = workflow["nodes"][0]["properties"]["models"]
        self.assertEqual(len(node1_models), 1)
        self.assertEqual(node1_models[0]["name"], "replacement_with_sidecar.safetensors")
        self.assertEqual(
            node1_models[0]["url"],
            "https://civitai.com/api/download/models/999?type=Model",
        )
        # Node 2 had no sidecar URL and a different filename -> stale_old_b removed, stale URL NOT copied!
        self.assertNotIn("models", workflow["nodes"][1]["properties"])


if __name__ == "__main__":
    unittest.main()
