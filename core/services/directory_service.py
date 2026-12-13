"""Directory and subfolder discovery used by HTTP route adapters."""

import asyncio
import os

from ..path_utils import (
    HIDDEN_SIDECAR_DIRS,
    normalize_folder_path_values,
    normalize_string_values,
)
from ..request_utils import read_optional_object_payload, read_text_field
from ..routes.context import RouteContext


class DirectoryService:
    """Coordinate configured model directory and subfolder discovery."""

    def __init__(self, context: RouteContext):
        self.template_key_aliases = context.require("TEMPLATE_KEY_ALIASES")
        self.dedupe_local_base_directories = context.require(
            "dedupe_local_base_directories"
        )
        self.get_category_folder_keys = context.require("get_category_folder_keys")
        self.get_comfy_root_path = context.require("get_comfy_root_path")
        self.get_default_root_for_category = context.require(
            "get_default_root_for_category"
        )
        self.get_download_directory = context.require("get_download_directory")
        self.get_enabled_download_categories = context.require(
            "get_enabled_download_categories"
        )
        self.get_local_path_identity = context.require("get_local_path_identity")
        self.is_path_within = context.require("is_path_within")
        self.is_civarchive_available = context.require("is_civarchive_available")
        self.is_lora_manager_archive_available = context.require(
            "is_lora_manager_archive_available"
        )
        self.load_resolver_settings = context.require("load_resolver_settings")
        self.normalize_download_category = context.require(
            "normalize_download_category"
        )
        self.prefer_local_base_directory = context.require(
            "prefer_local_base_directory"
        )
        self.extension = context.require("self")
        self.split_path_segments = context.require("split_path_segments")
        self.web = context.require("web")

    async def get_directories(self, request):
        """Get available model directories."""
        import folder_paths

        categories = self.get_enabled_download_categories(
            list(folder_paths.folder_names_and_paths.keys())
        )
        directories = {}
        for category in categories:
            path = self.get_download_directory(category)
            if path:
                directories[category] = path

        return self.web.json_response(directories)

    async def get_root_directories(self, request):
        """Get configured ComfyUI root directories for path settings."""
        import folder_paths

        known_categories = set(folder_paths.folder_names_and_paths.keys())
        skip_categories = {"custom_nodes", "configs"}
        categories = self.get_enabled_download_categories(
            list(known_categories)
        )
        category_source_keys = {}
        for category in [*known_categories]:
            folder_key = self.normalize_download_category(category)
            if folder_key:
                category_source_keys.setdefault(folder_key, []).append(category)

        roots = {}
        settings = self.load_resolver_settings()
        comfy_root = self.get_comfy_root_path(folder_paths)
        for category in categories:
            folder_key = self.normalize_download_category(category)
            if folder_key in known_categories:
                raw_candidate_keys = [folder_key]
            else:
                raw_candidate_keys = [
                    folder_key,
                    *self.template_key_aliases.get(folder_key, ()),
                    *category_source_keys.get(folder_key, []),
                ]
            if folder_key == "ultralytics":
                raw_candidate_keys = [
                    candidate_key
                    for candidate_key in raw_candidate_keys
                    if str(candidate_key or "").strip().lower() != "yolo"
                ]

            candidate_keys = []
            for candidate_key in raw_candidate_keys:
                if (
                    candidate_key
                    and candidate_key in known_categories
                    and candidate_key not in candidate_keys
                ):
                    candidate_keys.append(candidate_key)
            paths = []
            for candidate_key in candidate_keys:
                paths.extend(
                    normalize_folder_path_values(
                        folder_paths.get_folder_paths(candidate_key)
                    )
                )
            if folder_key == "ultralytics":
                normalized_ultralytics_paths = []
                for path in paths:
                    normalized_path = os.path.normpath(str(path or ""))
                    basename = os.path.basename(normalized_path).lower()
                    if basename == "yolo":
                        continue
                    parent_dir = os.path.dirname(normalized_path)
                    if (
                        basename in {"bbox", "segm"}
                        and os.path.basename(parent_dir).lower()
                        == "ultralytics"
                    ):
                        normalized_path = parent_dir
                    normalized_ultralytics_paths.append(normalized_path)
                paths = normalized_ultralytics_paths
            preferred_directory = self.get_default_root_for_category(
                folder_key,
                settings,
            )
            normalized_paths = self.dedupe_local_base_directories(
                paths,
                preferred_directory=preferred_directory,
                comfy_root=comfy_root,
            )
            roots[folder_key] = normalized_paths

        for raw_key in known_categories:
            if (
                not raw_key
                or raw_key in skip_categories
                or raw_key in roots
            ):
                continue
            raw_paths = normalize_folder_path_values(
                folder_paths.get_folder_paths(raw_key)
            )
            roots[raw_key] = self.dedupe_local_base_directories(
                raw_paths,
                comfy_root=comfy_root,
            )

        return self.web.json_response(roots)

    async def get_capabilities(self, request):
        """Get optional source capabilities available in this install."""
        from ..custom_nodes import get_custom_node_integrations
        from ..type_utils import get_model_category_aliases
        from ..workflow.widgets import NODE_TYPE_MODEL_WIDGET_CATEGORIES

        return self.web.json_response(
            {
                "category_aliases": get_model_category_aliases(),
                "sources": {
                    "civarchive": self.is_civarchive_available(),
                    "lora_manager_archive": self.is_lora_manager_archive_available(),
                },
                "node_rules": NODE_TYPE_MODEL_WIDGET_CATEGORIES,
                "custom_node_integrations": get_custom_node_integrations(),
            }
        )

    async def get_installed_custom_nodes(self, request):
        """Return installed ComfyUI node definitions for node support requests."""
        from ..custom_nodes import list_installed_custom_nodes

        nodes = await asyncio.to_thread(list_installed_custom_nodes)
        return self.web.json_response({"nodes": nodes})

    async def inspect_custom_node_endpoint(self, request):
        """Inspect a selected node type and return GitHub issue and agent payloads."""
        from ..custom_nodes import inspect_custom_node

        data = await read_optional_object_payload(request)
        try:
            node_type = read_text_field(
                data,
                "node_type",
                contract_name="Inspect custom node request",
            )
        except TypeError as exc:
            return self.web.json_response({"error": str(exc)}, status=400)
        if not node_type:
            return self.web.json_response({"error": "node_type is required"}, status=400)
        sample_node = data.get("sample_node")
        if sample_node is not None and not isinstance(sample_node, dict):
            return self.web.json_response(
                {"error": "sample_node must be an object"}, status=400
            )
        report = await asyncio.to_thread(
            inspect_custom_node,
            node_type,
            sample_node,
        )
        return self.web.json_response(report)

    async def get_subfolders(self, request):
        """Get known subfolders for a category using ComfyUI folder_paths."""
        import folder_paths

        raw_category = (request.match_info.get("category") or "").strip()
        category = self.normalize_download_category(raw_category)

        if not category or category == "unknown":
            return self.web.json_response([])

        known_categories = set(folder_paths.folder_names_and_paths.keys())
        folder_keys = self.get_category_folder_keys(category)
        available_folder_keys = [
            folder_key for folder_key in folder_keys if folder_key in known_categories
        ]
        if not available_folder_keys:
            self.extension.logger.debug(
                f"Model Resolver: skipping subfolder lookup for unknown category "
                f"'{raw_category}' -> '{category}'"
            )
            return self.web.json_response([])

        subfolders = {}
        settings = self.load_resolver_settings()
        comfy_root = self.get_comfy_root_path(folder_paths)
        preferred_directory = (
            self.get_default_root_for_category(category, settings)
            or self.get_download_directory(category)
            or ""
        )

        hidden_sidecar_dirs = {
            str(name).strip().lower() for name in HIDDEN_SIDECAR_DIRS
        }

        def add_subfolder(rel_path, base_dir=""):
            segments = self.split_path_segments(rel_path)
            if not segments or any(
                seg.lower() in hidden_sidecar_dirs for seg in segments
            ):
                return
            rel_path = "/".join(segments)
            if not rel_path or rel_path == ".":
                return
            base_dir = os.path.abspath(base_dir) if base_dir else ""
            base_identity = (
                self.get_local_path_identity(base_dir) if base_dir else ""
            )
            key = (rel_path.lower(), base_identity)
            base_label = (
                os.path.basename(os.path.normpath(base_dir))
                if base_dir
                else ""
            )
            current = subfolders.get(key)
            if current and not self.prefer_local_base_directory(
                base_dir,
                current.get("base_directory", ""),
                preferred_directory,
                comfy_root,
            ):
                return
            subfolders[key] = {
                "value": rel_path,
                "label": rel_path,
                "base_label": base_label,
                "base_directory": base_dir,
            }

        raw_base_dirs = []
        for folder_key in available_folder_keys:
            for base_dir in normalize_folder_path_values(
                folder_paths.get_folder_paths(folder_key)
            ):
                if not base_dir or not os.path.isdir(base_dir):
                    continue
                raw_base_dirs.append(base_dir)
        base_dirs = self.dedupe_local_base_directories(
            raw_base_dirs,
            preferred_directory=preferred_directory,
            comfy_root=comfy_root,
        )

        def find_base_dir(full_path):
            if not full_path:
                return ""
            for base_dir in base_dirs:
                if self.is_path_within(full_path, base_dir):
                    return base_dir
            return ""

        for folder_key in available_folder_keys:
            filenames = normalize_string_values(
                folder_paths.get_filename_list(folder_key)
            )
            for rel_path in filenames:
                if not isinstance(rel_path, str):
                    continue
                base_dir = ""
                try:
                    base_dir = find_base_dir(
                        folder_paths.get_full_path(folder_key, rel_path)
                    )
                except Exception:
                    base_dir = ""
                parts = self.split_path_segments(rel_path)
                if len(parts) <= 1:
                    continue
                current = ""
                for part in parts[:-1]:
                    current = f"{current}/{part}" if current else part
                    add_subfolder(current, base_dir)

        for base_dir in base_dirs:
            for root, dirs, _files in os.walk(base_dir):
                dirs[:] = [
                    dirname
                    for dirname in dirs
                    if str(dirname or "").strip().lower() not in hidden_sidecar_dirs
                ]
                rel_root = os.path.relpath(root, base_dir)
                for dirname in dirs:
                    rel_path = (
                        dirname
                        if rel_root in ("", ".")
                        else os.path.join(rel_root, dirname)
                    )
                    add_subfolder(rel_path, base_dir)

        value_counts = {}
        for item in subfolders.values():
            value_key = item.get("value", "").lower()
            value_counts[value_key] = value_counts.get(value_key, 0) + 1

        response_items = []
        for item in subfolders.values():
            value = item.get("value", "")
            base_label = item.get("base_label", "")
            label = (
                f"{value} ({base_label})"
                if base_label and value_counts.get(value.lower(), 0) > 1
                else value
            )
            response_items.append(
                {
                    "value": value,
                    "label": label,
                    "base_directory": item.get("base_directory", ""),
                }
            )

        return self.web.json_response(
            sorted(
                response_items,
                key=lambda item: (
                    item.get("value", "").lower(),
                    item.get("base_directory", "").lower(),
                ),
            )
        )
