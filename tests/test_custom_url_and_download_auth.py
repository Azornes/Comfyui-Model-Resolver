import asyncio
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests

from core.download.api import context as downloader
from core.download.orchestrator import download_file
from core.network_utils import UnsafeUrlError, host_matches_domain, request_public_url
from core.path_utils import get_filename_from_path
from core.routes.context import RouteContext
from core.services.custom_url_service import CustomUrlService
from core.type_utils import (
    build_model_result,
    looks_like_model_file,
    normalize_category_to_model_type,
    normalize_sha256,
)


class _DummyWeb:
    @staticmethod
    def json_response(payload, status=200):
        return {"status": status, "payload": payload}


class _DummyRequest:
    def __init__(self, payload):
        self._payload = payload

    async def json(self):
        return self._payload


def _build_custom_url_service(request_public_url_fn=None):
    from core.sources.civarchive import parse_civarchive_url
    from core.sources.civitai import get_civitai_download_url, parse_civitai_url

    extension = SimpleNamespace(
        logger=SimpleNamespace(
            info=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            error=lambda *a, **k: None,
            debug=lambda *a, **k: None,
        )
    )
    ctx_map = {
        "self": extension,
        "UnsafeUrlError": UnsafeUrlError,
        "asyncio": asyncio,
        "build_model_result": build_model_result,
        "build_civarchive_custom_result": lambda *a, **k: None,
        "build_civitai_custom_result": lambda *a, **k: None,
        "build_huggingface_custom_result": lambda *a, **k: None,
        "extract_sha256_from_metadata": lambda *a, **k: "",
        "get_civarchive_model_details": lambda *a, **k: None,
        "get_civitai_download_url": get_civitai_download_url,
        "get_civitai_model_details": lambda *a, **k: None,
        "get_filename_from_path": get_filename_from_path,
        "host_matches_domain": host_matches_domain,
        "looks_like_model_file": looks_like_model_file,
        "normalize_category_to_model_type": normalize_category_to_model_type,
        "normalize_sha256": normalize_sha256,
        "parse_civarchive_url": parse_civarchive_url,
        "parse_civitai_url": parse_civitai_url,
        "resolve_civarchive_by_hash": lambda *a, **k: None,
        "resolve_civarchive_model_version": lambda *a, **k: None,
        "resolve_civitai_version_custom_result": lambda *a, **k: None,
        "search_local_matches_by_hash": lambda *a, **k: [],
        "time": time,
        "validate_public_http_url": lambda u: str(u).strip(),
        "web": _DummyWeb,
    }
    if request_public_url_fn is not None:
        ctx_map["request_public_url"] = request_public_url_fn
    return CustomUrlService(RouteContext(ctx_map))


class CustomUrlHeadProbeSecurityTests(unittest.TestCase):
    def test_civarchive_direct_download_uses_request_public_url_and_closes_response(self):
        probe_resp = MagicMock()
        probe_resp.headers = {
            "content-disposition": 'attachment; filename="recovered_archive.safetensors"'
        }
        calls = []

        def fake_request_public_url(method, url, **kwargs):
            calls.append((method, url, kwargs))
            return probe_resp, url, {}

        service = _build_custom_url_service(request_public_url_fn=fake_request_public_url)
        with patch("requests.head", side_effect=AssertionError("raw requests.head must not be called")):
            resp = asyncio.run(
                service.custom_url(
                    _DummyRequest({"url": "https://civarchive.com/api/download/424242"})
                )
            )

        self.assertEqual(200, resp["status"])
        self.assertEqual("recovered_archive.safetensors", resp["payload"]["result"]["filename"])
        self.assertEqual("civarchive", resp["payload"]["source"])
        self.assertEqual(1, len(calls))
        self.assertEqual("HEAD", calls[0][0])
        self.assertEqual("https://civarchive.com/api/download/424242", calls[0][1])
        probe_resp.close.assert_called_once()

    def test_civarchive_direct_download_blocks_ssrf_redirect_to_loopback(self):
        redirect_resp = MagicMock(
            status_code=302,
            headers={"Location": "http://127.0.0.1:8188/internal-secret"},
        )
        head_urls = []

        def fake_head(url, **kwargs):
            head_urls.append((url, kwargs.get("allow_redirects")))
            if "civarchive.com" in url:
                return redirect_resp
            raise AssertionError(f"SSRF redirect target should never be requested: {url}")

        service = _build_custom_url_service(request_public_url_fn=request_public_url)
        with patch(
            "core.network_utils.validate_public_http_url",
            side_effect=lambda u: (
                u
                if "civarchive.com" in str(u)
                else (_ for _ in ()).throw(UnsafeUrlError("Blocked private target"))
            ),
        ), patch("core.network_utils.requests.head", side_effect=fake_head):
            resp = asyncio.run(
                service.custom_url(
                    _DummyRequest({"url": "https://civarchive.com/api/download/999999"})
                )
            )

        self.assertEqual(200, resp["status"])
        self.assertEqual("999999", resp["payload"]["result"]["filename"])
        self.assertEqual([("https://civarchive.com/api/download/999999", False)], head_urls)
        redirect_resp.close.assert_called_once()

    def test_civitai_version_fallback_head_probe_uses_request_public_url_and_blocks_ssrf(self):
        ok_resp = MagicMock()
        ok_resp.headers = {
            "content-disposition": 'attachment; filename="civitai_fallback_v1.safetensors"'
        }
        service = _build_custom_url_service(
            request_public_url_fn=lambda method, url, **kw: (ok_resp, url, {})
        )
        with patch("requests.head", side_effect=AssertionError("raw requests.head must not be called")):
            resp = asyncio.run(
                service.custom_url(
                    _DummyRequest({"url": "https://civitai.com/api/download/models/777111"})
                )
            )
        self.assertEqual(200, resp["status"])
        self.assertEqual("civitai_fallback_v1.safetensors", resp["payload"]["result"]["filename"])
        ok_resp.close.assert_called_once()

        ssrf_service = _build_custom_url_service(
            request_public_url_fn=lambda *a, **kw: (_ for _ in ()).throw(
                UnsafeUrlError("Private, local, and reserved download addresses are not allowed")
            )
        )
        resp_ssrf = asyncio.run(
            ssrf_service.custom_url(
                _DummyRequest({"url": "https://civitai.com/api/download/models/777222"})
            )
        )
        self.assertEqual(200, resp_ssrf["status"])
        self.assertEqual("civitai-777222", resp_ssrf["payload"]["result"]["filename"])

        non_model_resp = MagicMock()
        non_model_resp.headers = {
            "content-disposition": 'attachment; filename="notes_readme.txt"'
        }
        non_model_service = _build_custom_url_service(
            request_public_url_fn=lambda method, url, **kw: (non_model_resp, url, {})
        )
        resp_non_model = asyncio.run(
            non_model_service.custom_url(
                _DummyRequest({"url": "https://civitai.com/api/download/models/777333"})
            )
        )
        self.assertEqual(200, resp_non_model["status"])
        self.assertEqual("civitai-777333", resp_non_model["payload"]["result"]["filename"])
        non_model_resp.close.assert_called_once()


class OrchestratorDomainAuthParityTests(unittest.TestCase):
    def setUp(self):
        super().setUp()
        from core.network_guard import get_connectivity_guard, get_rate_limit_coordinator

        get_rate_limit_coordinator().clear()
        get_connectivity_guard().clear()

    def tearDown(self):
        super().tearDown()
        from core.network_guard import get_connectivity_guard, get_rate_limit_coordinator

        get_rate_limit_coordinator().clear()
        get_connectivity_guard().clear()

    def _make_http_error_response(self, status_code: int, text: str) -> MagicMock:
        resp = MagicMock()
        resp.status_code = status_code
        resp.text = text
        resp.headers = {}
        err = requests.exceptions.HTTPError(f"{status_code} Error", response=resp)
        resp.raise_for_status.side_effect = err
        return resp

    def test_hf_co_401_with_bad_token_retries_anonymously_and_succeeds(self):
        captured_headers = []
        payload = b"SAFE_CONTENT_BYTES_" * 64

        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.headers = {
            "content-length": str(len(payload)),
            "content-type": "application/octet-stream",
        }
        ok_resp.raise_for_status.return_value = None
        ok_resp.iter_content.return_value = [payload]

        err_resp = self._make_http_error_response(401, "Invalid credentials")

        def fake_request_public_url(method, url, **kwargs):
            hdrs = dict(kwargs.get("headers") or {})
            captured_headers.append(hdrs)
            if len(captured_headers) == 1:
                return err_resp, url, hdrs
            return ok_resp, url, hdrs

        with tempfile.TemporaryDirectory() as tmpdir:
            dest_path = os.path.join(tmpdir, "public_hf_co.pth")
            with patch.object(downloader, "_download_backend_from_settings", return_value="python"), \
                 patch.object(downloader, "_download_huggingface_worker", return_value=None), \
                 patch.object(downloader, "_download_huggingface_xet", return_value=None), \
                 patch.object(downloader, "request_public_url", side_effect=fake_request_public_url), \
                 patch.object(downloader, "write_model_resolver_metadata", return_value=""), \
                 patch.object(downloader, "invalidate_model_caches"):
                result = download_file(
                    "https://hf.co/public-org/public-repo/resolve/main/public_hf_co.pth",
                    dest_path,
                    "test_hf_co_anon_retry",
                    headers={"Authorization": "Bearer hf_invalid_token"},
                    dependencies=downloader,
                )

            self.assertTrue(result["success"], msg=f"Expected success, got: {result}")
            self.assertEqual(2, len(captured_headers))
            self.assertIn("Authorization", captured_headers[0])
            self.assertNotIn("Authorization", captured_headers[1])
            self.assertTrue(os.path.isfile(dest_path))
            with open(dest_path, "rb") as fh:
                self.assertEqual(payload, fh.read())

    def test_hf_co_403_gated_repo_formats_huggingface_license_error(self):
        gated_resp = self._make_http_error_response(
            403,
            "Access to model black-forest-labs/FLUX.1-dev is restricted and you are not in the authorized list.",
        )
        call_count = 0

        def fake_request_public_url(method, url, **kwargs):
            nonlocal call_count
            call_count += 1
            return gated_resp, url, dict(kwargs.get("headers") or {})

        with tempfile.TemporaryDirectory() as tmpdir:
            dest_path = os.path.join(tmpdir, "flux_gated.pth")
            with patch.object(downloader, "_download_backend_from_settings", return_value="python"), \
                 patch.object(downloader, "_download_huggingface_worker", return_value=None), \
                 patch.object(downloader, "_download_huggingface_xet", return_value=None), \
                 patch.object(downloader, "request_public_url", side_effect=fake_request_public_url), \
                 patch.object(downloader, "write_model_resolver_metadata", return_value=""):
                result = download_file(
                    "https://hf.co/black-forest-labs/FLUX.1-dev/resolve/main/flux_gated.pth",
                    dest_path,
                    "test_hf_co_gated",
                    headers={"Authorization": "Bearer hf_valid_but_unapproved"},
                    dependencies=downloader,
                )

        self.assertFalse(result["success"])
        self.assertEqual(1, call_count)
        self.assertIn("black-forest-labs/FLUX.1-dev", result["error"])
        self.assertIn("license agreement", result["error"].lower())

    def test_civitai_red_401_and_spoofed_query_host_auth_error_messages(self):
        err_resp = self._make_http_error_response(401, "Unauthorized")

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(downloader, "_download_backend_from_settings", return_value="python"), \
                 patch.object(
                    downloader,
                    "request_public_url",
                    side_effect=lambda method, url, **kw: (err_resp, url, {}),
                 ), \
                 patch.object(downloader, "write_model_resolver_metadata", return_value=""):
                civitai_res = download_file(
                    "https://civitai.red/api/download/models/123456",
                    os.path.join(tmpdir, "red_model.pth"),
                    "test_civitai_red_401",
                    dependencies=downloader,
                )
                spoofed_res = download_file(
                    "https://evil.example/download?ref=huggingface.co",
                    os.path.join(tmpdir, "spoofed_model.pth"),
                    "test_spoofed_host_401",
                    dependencies=downloader,
                )

        self.assertFalse(civitai_res["success"])
        self.assertIn("CivitAI API key may be required", civitai_res["error"])
        self.assertFalse(spoofed_res["success"])
        self.assertEqual(
            "Unauthorized (HTTP 401): Authentication required.",
            spoofed_res["error"],
        )


if __name__ == "__main__":
    unittest.main()
