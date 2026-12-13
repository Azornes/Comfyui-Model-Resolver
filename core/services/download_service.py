"""Download orchestration service used by HTTP route adapters."""

import os
from urllib.parse import unquote, urlparse

from ..contracts import DownloadSpec
from ..request_utils import (
    coerce_integer_identifier,
    read_bool_field,
    read_first_identifier_field,
    read_first_text_field,
    read_optional_object_payload,
    read_text_field,
)
from ..routes.context import RouteContext


class DownloadService:
    """Coordinate download requests without embedding business logic in routes."""

    def __init__(self, context: RouteContext):
        self.aria2_install_error = context.require("Aria2InstallError")
        self.unsafe_url_error = context.require("UnsafeUrlError")
        self.asyncio = context.require("asyncio")
        self.cancel_download_fn = context.require("cancel_download")
        self.clear_completed_downloads_fn = context.require(
            "clear_completed_downloads"
        )
        self.delete_badsha_download_fn = context.get("delete_badsha_download")
        self.get_all_progress_fn = context.require("get_all_progress")
        self.get_aria2_status_fn = context.require("get_aria2_status")
        self.get_civarchive_model_details = context.require(
            "get_civarchive_model_details"
        )
        self.get_civitai_model_details = context.require("get_civitai_model_details")
        self.get_default_root_for_category = context.require(
            "get_default_root_for_category"
        )
        self.get_download_directory = context.require("get_download_directory")
        self.get_filename_from_path = context.require("get_filename_from_path")
        self.get_override_settings_from_request = context.require(
            "get_override_settings_from_request"
        )
        self.get_progress_fn = context.require("get_progress")
        self.host_matches_domain = context.require("host_matches_domain")
        self.install_aria2_engine = context.require("install_aria2_engine")
        self.is_allowed_model_download_filename = context.require(
            "is_allowed_model_download_filename"
        )
        self.load_resolver_settings = context.require("load_resolver_settings")
        self.normalize_download_category = context.require(
            "normalize_download_category"
        )
        self.pause_download_fn = context.require("pause_download")
        self.resolve_download_subfolder = context.require(
            "resolve_download_subfolder"
        )
        self.resume_download_fn = context.require("resume_download")
        self.save_resolver_settings = context.require("save_resolver_settings")
        self.sanitize_download_filename = context.require(
            "sanitize_download_filename"
        )
        self.extension = context.require("self")
        self.split_path_segments = context.require("split_path_segments")
        self.start_aria2_daemon = context.require("start_aria2_daemon")
        self.start_background_download = context.require("start_background_download")
        self.stop_aria2_daemon = context.require("stop_aria2_daemon")
        self.validate_public_http_url = context.require("validate_public_http_url")
        self.web = context.require("web")

    @property
    def logger(self):
        return self.extension.logger

    async def download_model(self, request):
        """Validate and start a background model download."""
        data = await read_optional_object_payload(request)
        try:
            url = read_text_field(
                data,
                "url",
                contract_name="Download request",
            )
            filename = read_text_field(
                data,
                "filename",
                contract_name="Download request",
            )
            category_value = read_text_field(
                data,
                "category",
                default="checkpoints",
                contract_name="Download request",
            )
            subfolder = read_text_field(
                data,
                "subfolder",
                contract_name="Download request",
            )
            base_directory = read_text_field(
                data,
                "base_directory",
                contract_name="Download request",
            )
            hf_token = read_text_field(
                data,
                "hf_token",
                contract_name="Download request",
            )
            civitai_key = read_text_field(
                data,
                "civitai_key",
                contract_name="Download request",
            )
            civitai_session_token = read_text_field(
                data,
                "civitai_session_token",
                contract_name="Download request",
            )
        except TypeError as exc:
            return self.web.json_response({"error": str(exc)}, status=400)

        category = self.normalize_download_category(
            category_value
        )
        if not category or category.strip().lower() in {"custom_nodes", "configs"}:
            return self.web.json_response(
                {"error": f"Not a valid model category: {category_value}"},
                status=400,
            )
        path_metadata = data.get("path_metadata", {})
        if path_metadata is None:
            path_metadata = {}
        elif not isinstance(path_metadata, dict):
            return self.web.json_response(
                {"error": "Download path metadata must be an object"},
                status=400,
            )
        download_metadata = data.get("download_metadata")
        if download_metadata is None:
            download_metadata = data.get("metadata")
        if download_metadata is None:
            download_metadata = {}
        if not isinstance(download_metadata, dict):
            return self.web.json_response(
                {"error": "Download metadata must be an object"},
                status=400,
            )
        download_metadata = dict(download_metadata)
        try:
            metadata_source = read_first_text_field(
                download_metadata,
                ("details_source", "source"),
                contract_name="Download metadata",
            )
            if not metadata_source:
                metadata_source = read_first_text_field(
                    path_metadata,
                    ("source",),
                    contract_name="Download path metadata",
                )

            raw_model_id = read_first_identifier_field(
                download_metadata,
                ("model_id", "modelId"),
                contract_name="Download metadata",
            )
            if raw_model_id is None:
                raw_model_id = read_first_identifier_field(
                    path_metadata,
                    ("model_id",),
                    contract_name="Download path metadata",
                )
            raw_version_id = read_first_identifier_field(
                download_metadata,
                ("version_id", "versionId"),
                contract_name="Download metadata",
            )
            if raw_version_id is None:
                raw_version_id = read_first_identifier_field(
                    path_metadata,
                    ("version_id",),
                    contract_name="Download path metadata",
                )

        except (TypeError, ValueError) as exc:
            return self.web.json_response({"error": str(exc)}, status=400)
        settings = self.load_resolver_settings()
        if not base_directory:
            base_directory = self.get_default_root_for_category(category, settings)
        subfolder = self.resolve_download_subfolder(
            category,
            subfolder,
            path_metadata,
            settings,
        )

        if not url:
            return self.web.json_response({"error": "URL is required"}, status=400)
        try:
            url = await self.asyncio.to_thread(self.validate_public_http_url, url)
        except self.unsafe_url_error as exc:
            return self.web.json_response({"error": str(exc)}, status=400)

        download_host = urlparse(url).hostname

        if not filename:
            filename = self.get_filename_from_path(unquote(urlparse(url).path))
        filename = self.sanitize_download_filename(filename)

        if not filename:
            return self.web.json_response(
                {"error": "Could not determine filename"}, status=400
            )
        if not self.is_allowed_model_download_filename(filename):
            return self.web.json_response(
                {"error": "Unsupported model file extension"}, status=400
            )

        headers = {}
        if self.host_matches_domain(download_host, "huggingface.co", "hf.co"):
            if hf_token:
                headers["Authorization"] = f"Bearer {hf_token}"
        elif self.host_matches_domain(
            download_host,
            "civitai.com",
            "civitai.red",
        ):
            if civitai_key and "token=" not in url:
                url += f"{'&' if '?' in url else '?'}token={civitai_key}"
            if civitai_session_token:
                headers["Cookie"] = (
                    f"__Secure-civitai-token={civitai_session_token}"
                )

        inferred_source = ""
        if self.host_matches_domain(download_host, "civitai.com", "civitai.red"):
            inferred_source = "civitai"
        elif self.host_matches_domain(download_host, "huggingface.co", "hf.co"):
            inferred_source = "huggingface"

        source_name = str(metadata_source or inferred_source).strip().lower()
        source_token = source_name.replace("-", "_").replace(" ", "_")
        try:
            if source_token in {"huggingface", "hugging_face"}:
                # Hugging Face identifies repositories and revisions with
                # strings such as "owner/repo" and "main".  Civitai-style
                # numeric coercion would reject valid HF download metadata.
                model_id = raw_model_id
                version_id = raw_version_id
            else:
                model_id = coerce_integer_identifier(
                    raw_model_id,
                    "model_id",
                    contract_name="Download metadata",
                )
                version_id = coerce_integer_identifier(
                    raw_version_id,
                    "version_id",
                    contract_name="Download metadata",
                )
        except (TypeError, ValueError) as exc:
            return self.web.json_response({"error": str(exc)}, status=400)

        download_metadata.setdefault("filename", filename)
        download_metadata.setdefault("category", category)
        download_metadata.setdefault("download_url", url)
        download_metadata.setdefault("source_url", url)
        download_metadata.setdefault("path_metadata", path_metadata)
        download_metadata.setdefault(
            "source",
            metadata_source or inferred_source,
        )
        try:
            if (
                source_name == "civitai"
                and model_id
                and not download_metadata.get("civitai_details")
            ):
                details = await self.asyncio.to_thread(
                    self.get_civitai_model_details,
                    model_id,
                    version_id,
                    civitai_key,
                )
                if details:
                    download_metadata["civitai_details"] = details
            elif (
                source_name == "civarchive"
                and model_id
                and not download_metadata.get("civitai_details")
            ):
                details = await self.asyncio.to_thread(
                    self.get_civarchive_model_details,
                    model_id,
                    version_id,
                )
                if details:
                    download_metadata["civitai_details"] = details
        except Exception as metadata_error:
            self.logger.warning(
                f"Model metadata lookup failed: {metadata_error}"
            )

        target_directory = ""
        target_path = ""
        try:
            target_directory = self.get_download_directory(
                category,
                base_directory,
            ) or ""
            if target_directory and subfolder:
                target_directory = os.path.join(
                    target_directory,
                    *self.split_path_segments(subfolder),
                )
            if target_directory:
                target_path = os.path.join(target_directory, filename)
        except Exception:
            target_directory = ""
            target_path = ""

        try:
            download_spec = DownloadSpec(
                url=url,
                filename=filename,
                category=category,
                headers=headers,
                subfolder=subfolder,
                base_directory=base_directory,
                metadata=download_metadata,
                expected_sha256=download_metadata.get("sha256"),
            )
            download_id = self.start_background_download(**download_spec.to_kwargs())
        except (TypeError, ValueError) as exc:
            return self.web.json_response({"error": str(exc)}, status=400)

        return self.web.json_response(
            {
                "success": True,
                "download_id": download_id,
                "filename": filename,
                "category": category,
                "path": target_path,
                "directory": target_directory,
                "download_backend": settings.get("download_backend", "python"),
            }
        )

    async def get_download_progress(self, request):
        """Return progress for one download."""
        download_id = request.match_info["download_id"]
        progress = self.get_progress_fn(download_id)
        if progress:
            return self.web.json_response(progress)
        return self.web.json_response({"error": "Download not found"}, status=404)

    async def get_all_downloads_progress(self, request):
        """Return progress for all downloads."""
        return self.web.json_response(self.get_all_progress_fn())

    async def cancel_download(self, request):
        """Cancel a download in progress."""
        download_id = request.match_info["download_id"]
        self.cancel_download_fn(download_id)
        return self.web.json_response({"success": True})

    def _json_result_with_success_status(self, result):
        """Return a JSON result using HTTP status 200/400 from its success flag."""
        status = 200 if result.get("success") else 400
        return self.web.json_response(result, status=status)

    async def pause_download(self, request):
        """Pause an aria2 download."""
        download_id = request.match_info["download_id"]
        result = self.pause_download_fn(download_id)
        return self._json_result_with_success_status(result)

    async def resume_download(self, request):
        """Resume an aria2 download."""
        download_id = request.match_info["download_id"]
        result = self.resume_download_fn(download_id)
        return self._json_result_with_success_status(result)

    async def clear_completed_downloads(self, request):
        """Clear completed and failed downloads from progress memory."""
        self.clear_completed_downloads_fn()
        return self.web.json_response({"success": True})

    async def delete_bad_download(self, request):
        """Delete a corrupted (.badsha) download file and its metadata."""
        download_id = request.match_info.get("download_id") or ""
        path = None
        if request.can_read_body:
            data = await read_optional_object_payload(request)
            try:
                path = read_first_text_field(
                    data,
                    ("path", "bad_path"),
                    default=None,
                    contract_name="Delete bad download request",
                )
            except TypeError as exc:
                return self.web.json_response(
                    {"success": False, "error": str(exc)},
                    status=400,
                )
        if not callable(self.delete_badsha_download_fn):
            return self.web.json_response(
                {"success": False, "error": "delete_badsha_download unavailable"},
                status=500,
            )
        result = self.delete_badsha_download_fn(download_id=download_id, path=path)
        return self._json_result_with_success_status(result)

    async def aria2_status(self, request):
        """Report aria2 availability using optional request settings."""
        try:
            settings = await self.get_override_settings_from_request(request)
        except TypeError as exc:
            return self.web.json_response({"error": str(exc)}, status=400)
        result = await self.asyncio.to_thread(self.get_aria2_status_fn, settings)
        return self.web.json_response(result)

    async def aria2_start(self, request):
        """Start the aria2 daemon without starting a download."""
        try:
            settings = await self.get_override_settings_from_request(request)
        except TypeError as exc:
            return self.web.json_response({"error": str(exc)}, status=400)
        result = await self.asyncio.to_thread(self.start_aria2_daemon, settings)
        return self._json_result_with_success_status(result)

    async def aria2_stop(self, request):
        """Stop the aria2 daemon started by Model Resolver."""
        result = await self.asyncio.to_thread(self.stop_aria2_daemon)
        return self._json_result_with_success_status(result)

    async def aria2_install(self, request):
        """Install aria2 and persist the selected download backend."""
        payload = await read_optional_object_payload(request)
        try:
            force = read_bool_field(
                payload,
                "force",
                contract_name="Aria2 install request",
            )
        except TypeError as exc:
            return self.web.json_response({"error": str(exc)}, status=400)
        try:
            install_result = await self.asyncio.to_thread(
                self.install_aria2_engine,
                force,
            )
        except self.aria2_install_error as exc:
            self.logger.warning(f"Model Resolver aria2 install failed: {exc}")
            return self.web.json_response(
                {"success": False, "error": str(exc)},
                status=500,
            )
        settings = await self.asyncio.to_thread(
            self.save_resolver_settings,
            {
                "aria2c_path": install_result.get("aria2c_path", ""),
                "download_backend": "aria2",
            },
        )
        install_result["settings"] = settings
        return self.web.json_response(install_result)
