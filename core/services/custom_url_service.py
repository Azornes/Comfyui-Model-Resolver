"""Custom model URL service."""

from ..contracts import SearchResult
from ..local_hash_matches import collect_local_hash_matches_for_result
from ..network_utils import request_public_url as default_request_public_url
from ..request_utils import (
    read_first_text_field,
    read_optional_object_payload,
    read_text_field,
)
from ..routes.context import RouteContext
from ..sources.civitai import get_civitai_image_version_ids, parse_civitai_image_url
from .model_utils import CustomUrlDependencies, ModelServiceDependencies


class CustomUrlService(ModelServiceDependencies):
    """Resolve provider URLs into normalized model results."""

    def __init__(self, context: RouteContext):
        super().__init__(CustomUrlDependencies.from_context(context))

    async def custom_url(self, request):
        """Resolve a user-provided provider URL into a normal search result."""
        UnsafeUrlError = self.UnsafeUrlError
        asyncio = self.asyncio
        build_model_result = self.build_model_result
        build_civarchive_custom_result = self.build_civarchive_custom_result
        build_civitai_custom_result = self.build_civitai_custom_result
        build_huggingface_custom_result = self.build_huggingface_custom_result
        extract_sha256_from_metadata = self.extract_sha256_from_metadata
        get_civarchive_model_details = self.get_civarchive_model_details
        get_civitai_download_url = self.get_civitai_download_url
        get_civitai_model_details = self.get_civitai_model_details
        get_filename_from_path = self.get_filename_from_path
        host_matches_domain = self.host_matches_domain
        looks_like_model_file = self.looks_like_model_file
        normalize_category_to_model_type = self.normalize_category_to_model_type
        normalize_sha256 = self.normalize_sha256
        parse_civarchive_url = self.parse_civarchive_url
        parse_civitai_url = self.parse_civitai_url
        request_public_url = self.request_public_url or default_request_public_url
        resolve_civarchive_by_hash = self.resolve_civarchive_by_hash
        resolve_civarchive_model_version = self.resolve_civarchive_model_version
        resolve_civitai_version_custom_result = self.resolve_civitai_version_custom_result
        search_local_matches_by_hash = self.search_local_matches_by_hash
        time = self.time
        validate_public_http_url = self.validate_public_http_url
        web = self.web
        def _custom_result_timestamp():
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        def _as_search_result(value, source=""):
            if isinstance(value, SearchResult):
                return value
            return None

        def _probe_content_disposition_filename(probe_url):
            from ..download.validation import (
                extract_filename_from_content_disposition,
                is_allowed_model_download_filename,
            )

            resp = None
            try:
                resp, _final_url, _final_headers = request_public_url(
                    "HEAD",
                    probe_url,
                    headers={"User-Agent": "Mozilla/5.0"},
                    timeout=5,
                    stream=False,
                )
                cd = resp.headers.get("content-disposition")
                if cd:
                    cd_filename = extract_filename_from_content_disposition(cd)
                    if cd_filename and is_allowed_model_download_filename(cd_filename):
                        return cd_filename
            except Exception:
                return ""
            finally:
                if resp is not None:
                    try:
                        resp.close()
                    except Exception:
                        pass
            return ""

        def _build_direct_custom_download_result(url, source, expected_filename=""):
            from urllib.parse import urlparse

            filename = (
                get_filename_from_path(expected_filename)
                if (expected_filename and "." in get_filename_from_path(expected_filename))
                else ""
            )
            if not filename:
                parsed = urlparse(url)
                candidate_url_filename = get_filename_from_path(parsed.path)
                if candidate_url_filename and "." in candidate_url_filename:
                    filename = candidate_url_filename

            if not filename or not looks_like_model_file(url, filename):
                probed_filename = _probe_content_disposition_filename(url)
                if probed_filename:
                    filename = probed_filename

            if not filename:
                parsed = urlparse(url)
                filename = (
                    get_filename_from_path(parsed.path)
                    or get_filename_from_path(expected_filename)
                    or "model"
                )

            if not looks_like_model_file(url, filename):
                return None
            source = str(source or "custom").strip().lower()
            source_label = {
                "civarchive": "CivArchive",
                "civitai": "CivitAI",
                "huggingface": "HuggingFace",
            }.get(source, "Custom URL")
            return build_model_result(
                source,
                name=source_label,
                filename=filename,
                url=url,
                version_url=url,
                download_url=url,
                match_type="custom_url",
                details_source=source,
                custom_url=True,
                result_mode="compact_custom_url",
            )

        def _collect_custom_url_local_hash_matches(result, category):
            result_mapping = result.to_dict()
            source_key = str(result.source or "custom").strip().lower()
            sha256 = normalize_sha256(
                extract_sha256_from_metadata(result_mapping)
            )
            if not sha256:
                return []

            try:
                return collect_local_hash_matches_for_result(
                    sha256,
                    search_local_matches_by_hash=search_local_matches_by_hash,
                    category=category or None,
                    max_matches=20,
                    source=source_key,
                    filename=result.filename
                    or result.extra_value("path")
                    or "",
                )
            except Exception as hash_error:
                self.logger.warning(
                    f"Custom URL local metadata hash lookup failed for {source_key}:{sha256}: {hash_error}"
                )
                return []

        data = await read_optional_object_payload(request)
        try:
            raw_url = read_first_text_field(
                data,
                ("url", "custom_url"),
                contract_name="Custom URL request",
            )
            category = read_text_field(
                data,
                "category",
                contract_name="Custom URL request",
            )
            filename = read_text_field(
                data,
                "filename",
                contract_name="Custom URL request",
            )
            original_path = read_text_field(
                data,
                "original_path",
                contract_name="Custom URL request",
            )
            civitai_key = read_text_field(
                data,
                "civitai_key",
                contract_name="Custom URL request",
            )
            hf_token = read_text_field(
                data,
                "hf_token",
                contract_name="Custom URL request",
            )
        except TypeError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        if not raw_url:
            return web.json_response(
                {"error": "URL is required"}, status=400
            )

        if raw_url.startswith("hf://"):
            normalized_url = raw_url
        else:
            try:
                normalized_url = await asyncio.to_thread(
                    validate_public_http_url,
                    raw_url,
                )
            except UnsafeUrlError as exc:
                return web.json_response(
                    {"error": str(exc)},
                    status=400,
                )

        expected_filename = (
            filename
            or get_filename_from_path(original_path)
            or ""
        )

        result = None
        results = []
        unresolved_versions = []
        source = ""
        try:
            civitai_parsed = parse_civitai_url(normalized_url)
        except Exception:
            civitai_parsed = None
        try:
            civarchive_parsed = parse_civarchive_url(normalized_url)
        except Exception:
            civarchive_parsed = None

        image_id = parse_civitai_image_url(normalized_url)
        if image_id:
            source = "civitai"
            version_ids = await asyncio.to_thread(
                get_civitai_image_version_ids, image_id, civitai_key or None,
            )
            for version_id in version_ids:
                image_result = await asyncio.to_thread(
                    resolve_civitai_version_custom_result, version_id, "", civitai_key or None,
                )
                if isinstance(image_result, SearchResult):
                    results.append(image_result)
                else:
                    unresolved_versions.append(version_id)
            if not results:
                return web.json_response(
                    {"error": (
                        "No downloadable linked models could be resolved for this CivitAI image."
                        if version_ids else
                        "CivitAI did not provide any linked model versions for this image."
                    )},
                    status=400,
                )
            result = results[0]
        elif civitai_parsed:
            source = "civitai"
            model_id = civitai_parsed.model_id
            version_id = civitai_parsed.version_id
            if model_id:
                details = await asyncio.to_thread(
                    get_civitai_model_details,
                    model_id,
                    version_id,
                    civitai_key or None,
                )
                result = build_civitai_custom_result(
                    details,
                    expected_filename=expected_filename,
                    api_key=civitai_key or None,
                )
            elif version_id:
                result = await asyncio.to_thread(
                    resolve_civitai_version_custom_result,
                    version_id,
                    expected_filename,
                    civitai_key or None,
                )
            if not result and version_id:
                resolved_filename = expected_filename
                if not resolved_filename:
                    probe_url = get_civitai_download_url(version_id, civitai_key or None)
                    probed_filename = await asyncio.to_thread(
                        _probe_content_disposition_filename,
                        probe_url,
                    )
                    if probed_filename:
                        resolved_filename = probed_filename

                result = build_model_result(
                    "civitai",
                    version_id=version_id,
                    name=resolved_filename or f"CivitAI version {version_id}",
                    filename=resolved_filename or f"civitai-{version_id}",
                    url=normalized_url,
                    version_url=normalized_url,
                    download_url=get_civitai_download_url(
                        version_id,
                        civitai_key or None,
                    ),
                    match_type="custom_url",
                    details_source="civitai",
                    custom_url=True,
                    result_mode="compact_custom_url",
                )
        elif civarchive_parsed:
            source = "civarchive"
            if civarchive_parsed.sha256:
                result = await asyncio.to_thread(
                    resolve_civarchive_by_hash,
                    civarchive_parsed.sha256,
                    expected_filename,
                    False,
                    normalize_category_to_model_type(category),
                )
            else:
                model_id = civarchive_parsed.model_id
                version_id = civarchive_parsed.version_id
                if model_id:
                    result = await asyncio.to_thread(
                        resolve_civarchive_model_version,
                        model_id,
                        version_id,
                        expected_filename or str(model_id),
                        False,
                        True,
                    )
                    if not result:
                        details = await asyncio.to_thread(
                            get_civarchive_model_details,
                            model_id,
                            version_id,
                            True,
                        )
                        result = build_civarchive_custom_result(
                            details,
                            expected_filename=expected_filename,
                        )
            if result:
                result = _as_search_result(result, source="civarchive")
                if result is not None:
                    result = result.with_updates(
                        source="civarchive",
                        details_source="civarchive",
                        match_type="custom_url",
                        custom_url=True,
                    )
        else:
            from urllib.parse import urlparse

            parsed_direct = urlparse(normalized_url)
            direct_host = parsed_direct.hostname
            if (
                host_matches_domain(direct_host, "civarchive.com")
                and "/api/download/" in parsed_direct.path
            ):
                source = "civarchive"
                result = await asyncio.to_thread(
                    _build_direct_custom_download_result,
                    normalized_url,
                    "civarchive",
                    expected_filename,
                )
            else:
                result = await asyncio.to_thread(
                    build_huggingface_custom_result,
                    normalized_url,
                    expected_filename,
                    hf_token or None,
                )
                if result:
                    source = "huggingface"

        if not result:
            return web.json_response(
                {
                    "error": (
                        "Unsupported or unresolved URL. Use a HuggingFace file URL, "
                        "CivitAI model/image/download URL, or CivArchive model/hash URL."
                    )
                },
                status=400,
            )

        result = _as_search_result(result, source=source)
        if result is None:
            return web.json_response(
                {"error": "The URL resolved to an invalid model result"},
                status=400,
            )

        results = results or [result]
        results = [item.with_extra(
            provided_url=normalized_url,
            url_source="custom",
            searched_at=item.extra_value("searched_at")
            or _custom_result_timestamp(),
            category=item.extra_value("category") or ("" if image_id else category),
        ) for item in results]
        result = results[0]
        if expected_filename and not result.filename:
            result = result.with_updates(filename=expected_filename)
            results[0] = result

        if not (result.download_url or result.url):
            return web.json_response(
                {"error": "The URL resolved, but no download URL was found"},
                status=400,
            )

        source = source or result.source or "custom"
        local_hash_matches = []
        for item in results:
            local_hash_matches.extend(_collect_custom_url_local_hash_matches(
                item, "" if image_id else category,
            ))
        result_mapping = result.to_dict()
        response = {
            "success": True,
            "source": source,
            "result": result_mapping,
            "custom": [item.to_dict() for item in results],
            "unresolved_version_ids": unresolved_versions,
            "searched_sources": ["custom"],
            "local_hash_matches": [
                match.to_dict() for match in local_hash_matches
            ],
        }
        response[source] = result_mapping
        return web.json_response(response)
