"""Synchronous regression tests for Wave 7 download/preview/metadata resilience fixes."""

import hashlib
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.contracts import ResolvedModel
from core.download import api as download_api
from core.download import previews, state_store
from core.metadata_builder import build_missing_local_metadata
from core.path_utils import get_model_resolver_sidecar_path


class Wave7ResilienceFixesTests(unittest.TestCase):
    def test_rewrite_civitai_preview_url_supports_civitai_red_for_image_and_video(self):
        img_url = "https://image.civitai.red/xG1nkqKTMzGDvpLrqFT7WA/abc/original=true/sample.jpeg"
        vid_url = "https://image.civitai.red/xG1nkqKTMzGDvpLrqFT7WA/abc/original=true/sample.mp4"
        other_url = "https://example.org/original=true/sample.jpeg"

        self.assertEqual(
            "https://image.civitai.red/xG1nkqKTMzGDvpLrqFT7WA/abc/width=450,optimized=true/sample.jpeg",
            previews._rewrite_civitai_preview_url(img_url, "image"),
        )
        self.assertEqual(
            "https://image.civitai.red/xG1nkqKTMzGDvpLrqFT7WA/abc/transcode=true,width=450,optimized=true/sample.mp4",
            previews._rewrite_civitai_preview_url(vid_url, "video"),
        )
        self.assertEqual(
            other_url,
            previews._rewrite_civitai_preview_url(other_url, "image"),
        )

    def test_preview_download_tolerates_malformed_content_length_header(self):
        response = MagicMock()
        response.headers = {"Content-Length": "not-a-number"}
        response.iter_content.return_value = [b"chunk1", b"chunk2"]

        with patch.object(
            download_api.context,
            "request_public_url",
            return_value=(response, "https://image.civitai.red/sample.jpeg", {}),
        ):
            data = previews._download_preview_asset(
                "https://image.civitai.red/sample.jpeg",
                media_type="image",
                dependencies=download_api.context,
            )

        self.assertEqual(b"chunk1chunk2", data)
        response.close.assert_called_once()

    def test_clear_completed_persisted_transfers_removes_error_records(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = Path(tmpdir) / "downloads.json"
            state_store.save_download_spec("active-1", {"status": "downloading"}, state_file=state_file)
            state_store.save_download_spec("paused-1", {"status": "paused"}, state_file=state_file)
            state_store.save_download_spec("done-1", {"status": "completed"}, state_file=state_file)
            state_store.save_download_spec("err-1", {"status": "error"}, state_file=state_file)
            state_store.save_download_spec("cancel-1", {"status": "cancelled"}, state_file=state_file)

            state_store.clear_completed_persisted_transfers(state_file=state_file)
            remaining = state_store.read_persisted_downloads(state_file=state_file)

            self.assertEqual({"active-1", "paused-1"}, set(remaining.keys()))

    def test_restore_persisted_downloads_reads_python_part_size_and_tolerates_corrupt_numbers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = Path(tmpdir) / "downloads.json"
            dest_path = Path(tmpdir) / "resumed_py.safetensors"
            part_path = Path(f"{dest_path}.part")
            part_path.write_bytes(b"A" * 3000)

            state_store.save_download_spec(
                "dl-py-part",
                {
                    "url": "https://huggingface.co/org/repo/resolve/main/resumed_py.safetensors",
                    "filename": "resumed_py.safetensors",
                    "path": str(dest_path),
                    "directory": tmpdir,
                    "status": "downloading",
                    "total_size": 6000,
                    "downloaded": 100,
                    "download_backend": "python",
                },
                state_file=state_file,
            )
            state_store.save_download_spec(
                "dl-corrupt-nums",
                {
                    "url": "https://huggingface.co/org/repo/resolve/main/other.safetensors",
                    "filename": "other.safetensors",
                    "path": str(Path(tmpdir) / "other.safetensors"),
                    "directory": tmpdir,
                    "status": "paused",
                    "total_size": "corrupt-size",
                    "downloaded": "nan",
                    "download_backend": "python",
                },
                state_file=state_file,
            )

            progress = {}
            lock = threading.Lock()
            # Also exercises context.restore_persisted_downloads directly (must not raise TypeError)
            restored = download_api.context.restore_persisted_downloads(
                progress,
                lock,
                state_file=state_file,
            )

            self.assertEqual(2, restored)
            self.assertEqual(3000, progress["dl-py-part"]["downloaded"])
            self.assertEqual(50, progress["dl-py-part"]["progress"])
            self.assertEqual("paused", progress["dl-py-part"]["status"])
            self.assertEqual(0, progress["dl-corrupt-nums"]["total_size"])
            self.assertEqual(0, progress["dl-corrupt-nums"]["downloaded"])
            self.assertEqual(0, progress["dl-corrupt-nums"]["progress"])

    def test_metadata_builder_counts_and_repairs_corrupt_json_sidecar(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            model_path = os.path.join(tmpdir, "corrupt_sidecar_model.safetensors")
            payload_bytes = b"wave7-corrupt-sidecar-bytes"
            with open(model_path, "wb") as handle:
                handle.write(payload_bytes)
            expected_sha = hashlib.sha256(payload_bytes).hexdigest()

            sidecar_path = get_model_resolver_sidecar_path(model_path)
            os.makedirs(os.path.dirname(sidecar_path), exist_ok=True)
            with open(sidecar_path, "w", encoding="utf-8") as handle:
                handle.write("{corrupt json without closing brace")

            model = ResolvedModel(
                path=model_path,
                filename="corrupt_sidecar_model.safetensors",
                relative_path="corrupt_sidecar_model.safetensors",
                category="loras",
                base_directory=tmpdir,
            )
            result = build_missing_local_metadata(
                models=[model],
                force_rescan=False,
                worker_count=1,
                metadata_mode="calculate_fresh",
            )

            self.assertTrue(result["success"])
            self.assertEqual(1, result["invalid_metadata"])
            self.assertEqual(1, result["updated_metadata"])
            self.assertEqual(1, result["calculated_hashes"])
            with open(sidecar_path, "r", encoding="utf-8") as handle:
                repaired = json.load(handle)
            self.assertEqual(expected_sha, repaired["sha256"])
            self.assertEqual(len(payload_bytes), repaired["size"])


if __name__ == "__main__":
    unittest.main()
