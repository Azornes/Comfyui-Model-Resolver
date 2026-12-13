"""Synchronous regression tests for Wave 8 placement sidecar migration and path hardening."""

import asyncio
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import web

from core.exporter import is_inside_model_dirs
from core.model_classifier import (
    find_model_sidecars,
    get_target_root_for_category,
    move_misplaced_model,
)
from core.routes.context import RouteContext
from core.services.civitai_search_service import CivitAISearchService
from core.services.exporter_service import ExporterService
from core.services.hash_service import HashService


class Wave8PlacementAndPathHardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.checkpoints_dir = os.path.join(self.temp_dir, "models", "checkpoints")
        self.loras_dir = os.path.join(self.temp_dir, "models", "loras")
        self.custom_nodes_dir = os.path.join(self.temp_dir, "custom_nodes")
        self.configs_dir = os.path.join(self.temp_dir, "configs")
        for directory in (
            self.checkpoints_dir,
            self.loras_dir,
            self.custom_nodes_dir,
            self.configs_dir,
        ):
            os.makedirs(directory, exist_ok=True)

        self.fake_fp = MagicMock()
        self.fake_fp.folder_names_and_paths = {
            "checkpoints": ([self.checkpoints_dir], {".safetensors", ".ckpt"}),
            "loras": ([self.loras_dir], {".safetensors", ".ckpt"}),
            "custom_nodes": ([self.custom_nodes_dir], set()),
            "configs": ([self.configs_dir], {".yaml"}),
        }
        self.fake_fp.get_folder_paths.side_effect = lambda cat: {
            "checkpoints": [self.checkpoints_dir],
            "loras": [self.loras_dir],
            "custom_nodes": [self.custom_nodes_dir],
            "configs": [self.configs_dir],
        }.get(cat, [])

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_move_misplaced_model_migrates_beside_and_hidden_modelresolver_sidecars_with_collision_and_shared_stem(self):
        # 1. Shared stem: style_pair.safetensors + style_pair.ckpt in checkpoints/
        #    Beside style_pair.safetensors.modelresolver.json MUST move with style_pair.safetensors,
        #    while shared stem preview style_pair.preview.png MUST stay behind.
        src_sft = os.path.join(self.checkpoints_dir, "style_pair.safetensors")
        src_ckpt = os.path.join(self.checkpoints_dir, "style_pair.ckpt")
        src_mr = os.path.join(self.checkpoints_dir, "style_pair.safetensors.modelresolver.json")
        src_preview = os.path.join(self.checkpoints_dir, "style_pair.preview.png")
        for path, data in (
            (src_sft, b"lora-bytes"),
            (src_ckpt, b"ckpt-bytes"),
            (src_mr, b'{"sha256":"abc123"}'),
            (src_preview, b"png-bytes"),
        ):
            with open(path, "wb") as handle:
                handle.write(data)

        found = find_model_sidecars(src_sft)
        self.assertEqual([entry[0] for entry in found], [src_mr])

        with patch("core.resolver.invalidate_model_caches"):
            res = move_misplaced_model(
                source_path=src_sft,
                target_category="loras",
                folder_paths_module=self.fake_fp,
            )

        self.assertTrue(res["success"])
        self.assertTrue(os.path.isfile(os.path.join(self.loras_dir, "style_pair.safetensors")))
        self.assertTrue(
            os.path.isfile(os.path.join(self.loras_dir, "style_pair.safetensors.modelresolver.json"))
        )
        self.assertFalse(os.path.exists(src_mr))
        # Shared-stem preview stays with style_pair.ckpt
        self.assertTrue(os.path.isfile(src_preview))
        self.assertTrue(os.path.isfile(src_ckpt))

        # 2. Collision + hidden .cmr/{filename}.modelresolver.json
        existing_target = os.path.join(self.loras_dir, "collide_item.safetensors")
        with open(existing_target, "wb") as handle:
            handle.write(b"existing-lora")

        src_collide = os.path.join(self.checkpoints_dir, "collide_item.safetensors")
        cmr_dir = os.path.join(self.checkpoints_dir, ".cmr")
        os.makedirs(cmr_dir, exist_ok=True)
        src_hidden_mr = os.path.join(cmr_dir, "collide_item.safetensors.modelresolver.json")
        with open(src_collide, "wb") as handle:
            handle.write(b"moved-lora")
        with open(src_hidden_mr, "wb") as handle:
            handle.write(b'{"model_name":"Hidden Sidecar"}')

        with patch("core.resolver.invalidate_model_caches"):
            collide_res = move_misplaced_model(
                source_path=src_collide,
                target_category="loras",
                folder_paths_module=self.fake_fp,
            )

        self.assertTrue(collide_res["success"])
        expected_dest = os.path.join(self.loras_dir, "collide_item (2).safetensors")
        expected_hidden_mr = os.path.join(
            self.loras_dir, ".cmr", "collide_item (2).safetensors.modelresolver.json"
        )
        self.assertEqual(collide_res["target_path"], expected_dest)
        self.assertTrue(os.path.isfile(expected_dest))
        self.assertTrue(os.path.isfile(expected_hidden_mr))
        self.assertFalse(os.path.exists(src_hidden_mr))
        self.assertFalse(os.path.exists(cmr_dir))

    def test_placement_rejects_disallowed_non_model_categories(self):
        src_file = os.path.join(self.checkpoints_dir, "guard_model.safetensors")
        with open(src_file, "wb") as handle:
            handle.write(b"guard")

        for disallowed in ("custom_nodes", "configs", "CUSTOM_NODES", ""):
            self.assertIsNone(
                get_target_root_for_category(disallowed, src_file, self.fake_fp)
            )
            with self.assertRaises(ValueError):
                move_misplaced_model(
                    source_path=src_file,
                    target_category=disallowed,
                    folder_paths_module=self.fake_fp,
                )
        self.assertTrue(os.path.isfile(src_file))

    def test_exporter_null_byte_and_full_path_type_validation(self):
        with patch.dict("sys.modules", {"folder_paths": self.fake_fp}):
            self.assertFalse(is_inside_model_dirs("model\x00evil.safetensors"))
            self.assertFalse(is_inside_model_dirs(12345))  # type: ignore[arg-type]
            self.assertFalse(is_inside_model_dirs(["bad"]))  # type: ignore[arg-type]

        context = RouteContext({"web": web, "asyncio": asyncio})
        service = ExporterService(context)

        for bad_item in (
            {"name": "a.safetensors", "full_path": 123},
            {"name": "a.safetensors", "resolved_path": ["bad"]},
        ):
            req = MagicMock()
            req.can_read_body = True
            req.json = AsyncMock(return_value={"models": [bad_item]})
            resp = asyncio.run(service.export_lookup(req))
            self.assertEqual(resp.status, 400)

        with patch.dict("sys.modules", {"folder_paths": self.fake_fp}):
            req_null = MagicMock()
            req_null.can_read_body = True
            req_null.json = AsyncMock(return_value={"full_path": f"{self.loras_dir}/bad\x00.safetensors"})
            resp_null = asyncio.run(service.export_hash_start(req_null))
            self.assertEqual(resp_null.status, 400)

    def test_hash_service_rejects_null_byte_paths_with_400(self):
        fake_ext = MagicMock()
        ctx_values = {
            "FileManagerError": RuntimeError,
            "FileManagerUnavailableError": RuntimeError,
            "MODEL_RESOLVER_METADATA_SCHEMA": "comfyui-model-resolver",
            "MODEL_RESOLVER_METADATA_SCHEMA_VERSION": 1,
            "UnsupportedFileManagerPlatformError": RuntimeError,
            "asyncio": asyncio,
            "cancel_progress_response": MagicMock(),
            "get_existing_model_preview_path": MagicMock(),
            "get_filename_from_path": os.path.basename,
            "get_local_model_hash_metadata": MagicMock(),
            "get_progress_response": MagicMock(),
            "get_safe_model_resolver_sidecar_path": MagicMock(),
            "get_workflow_model_inventory": MagicMock(),
            "is_path_in_configured_model_roots": lambda p: True,
            "load_resolver_settings": MagicMock(return_value={}),
            "normalize_file_manager_path": MagicMock(),
            "normalize_sha256": lambda v: str(v or ""),
            "open_in_file_manager": MagicMock(),
            "os": os,
            "read_json_safe": MagicMock(return_value={}),
            "resolver_bool_setting": lambda v, d=False: bool(v),
            "run_in_background_thread": MagicMock(),
            "search_local_matches_by_hash": MagicMock(return_value=[]),
            "self": fake_ext,
            "web": web,
            "write_json_atomic": MagicMock(),
        }
        service = HashService(RouteContext(ctx_values))

        req_local = MagicMock()
        req_local.can_read_body = True
        req_local.json = AsyncMock(return_value={"path": f"{self.loras_dir}/bad\x00.safetensors"})
        resp_local = asyncio.run(service.local_model_hashes(req_local))
        self.assertEqual(resp_local.status, 400)

        req_calc = MagicMock()
        req_calc.can_read_body = True
        req_calc.json = AsyncMock(return_value={"file_path": f"{self.loras_dir}/bad\x00.safetensors"})
        _, err_resp = asyncio.run(service._get_validated_hash_file_request(req_calc))
        self.assertIsNotNone(err_resp)
        self.assertEqual(err_resp.status, 400)

    def test_civitai_search_service_rejects_null_byte_resolved_path_with_400(self):
        fake_path_utils = MagicMock()
        fake_path_utils.infer_category_from_path.return_value = "loras"
        overrides = {
            "web": web,
            "asyncio": asyncio,
            "path_utils": fake_path_utils,
            "self": MagicMock(),
        }
        ctx = MagicMock(spec=RouteContext)
        ctx.require.side_effect = lambda key: overrides.get(key, MagicMock())
        ctx.get.side_effect = lambda key, default=None: overrides.get(key, default)
        service = CivitAISearchService(ctx)

        req = MagicMock()
        req.can_read_body = True
        req.json = AsyncMock(
            return_value={
                "filename": "bad.safetensors",
                "category": "loras",
                "resolved_path": f"{self.loras_dir}/bad\x00.safetensors",
                "local_only": True,
            }
        )
        resp = asyncio.run(service.civitai_search(req))
        self.assertEqual(resp.status, 400)
        payload = json.loads(resp.text)
        self.assertIn("null byte", payload.get("error", "").lower())

    def test_is_path_within_and_placement_look_reject_null_bytes(self):
        from core.path_utils import is_path_within
        from core.services.placement_service import PlacementService

        poisoned = os.path.join(self.loras_dir, "bad\x00.safetensors")
        self.assertFalse(is_path_within(poisoned, self.loras_dir))

        ctx = MagicMock(spec=RouteContext)
        ctx.require.side_effect = lambda key: {"asyncio": asyncio, "web": web}.get(key)
        service = PlacementService(ctx)
        req = MagicMock()
        req.query = {"path": poisoned}
        resp = asyncio.run(service.look_placement(req))
        self.assertEqual(resp.status, 400)


if __name__ == "__main__":
    unittest.main()
