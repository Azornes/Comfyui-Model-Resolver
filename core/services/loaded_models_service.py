"""Loaded model inspection used by the HTTP route adapter."""

from ..contracts import ModelReference
from ..metadata_model_utils import normalize_models
from ..path_utils import normalize_string_values
from ..request_utils import (
    read_first_text_field,
    read_optional_object_payload,
    validate_workflow_payload,
)
from ..resolver import (
    extract_workflow_hash_metadata,
    extract_workflow_urls,
    get_local_model_sidecar_info,
    get_workflow_hash_info_for_ref,
    get_workflow_url_info_for_filename,
    normalize_workflow_download_url,
)
from ..routes.context import RouteContext
from ..type_utils import normalize_sha256
from ..workflow.formats import detect_workflow_format, normalize_workflow_payload
from ..workflow.traversal import iter_workflow_nodes_with_scope


class LoadedModelsService:
    """Build the list of models loaded by a workflow and expose its progress."""

    def __init__(self, context: RouteContext):
        self.adapt_custom_node_loaded_model = context.require(
            "adapt_custom_node_loaded_model"
        )
        self.asyncio = context.require("asyncio")
        self.get_filename_from_path = context.require("get_filename_from_path")
        self.get_progress_response = context.require("get_progress_response")
        self.get_workflow_model_inventory = context.require(
            "get_workflow_model_inventory"
        )
        self.extension = context.require("self")
        self.web = context.require("web")

    async def get_loaded_models(self, request):
        """Get all currently loaded models in the workflow."""
        data = await read_optional_object_payload(request)
        workflow_json, workflow_error = validate_workflow_payload(
            data.get("workflow"),
            empty_is_missing=True,
        )
        try:
            loaded_id = read_first_text_field(
                data,
                ("loaded_id", "progress_id"),
                contract_name="Loaded models request",
            )
        except TypeError as exc:
            return self.web.json_response({"error": str(exc)}, status=400)

        if workflow_error:
            return self.web.json_response(
                {"error": workflow_error}, status=400
            )

        if detect_workflow_format(workflow_json) == "api":
            try:
                workflow_json, _workflow_format = normalize_workflow_payload(
                    workflow_json
                )
            except ValueError as exc:
                return self.web.json_response({"error": str(exc)}, status=400)

        def update_loaded_progress(*args, **kwargs):
            self.extension._update_loaded_progress(loaded_id, *args, **kwargs)

        def get_workflow_node_count():
            return sum(
                1 for _ in iter_workflow_nodes_with_scope(workflow_json)
            )

        def interpolate_percent(start, end, current, total):
            if not total:
                return start
            try:
                ratio = max(0.0, min(1.0, float(current) / float(total)))
            except (TypeError, ValueError, ZeroDivisionError):
                ratio = 0.0
            return start + ((end - start) * ratio)

        def build_loaded_models_response():
            from ..type_utils import URN_TYPE_MAP
            from ..workflow.dynamic_widgets import get_lora_model_strength

            update_loaded_progress(
                "scanning",
                "Scanning local model index...",
                percent=5,
            )

            workflow_node_count = get_workflow_node_count()

            def update_workflow_analysis_progress(payload):
                self.extension._update_workflow_analysis_progress(
                    loaded_id,
                    workflow_node_count,
                    interpolate_percent,
                    payload,
                    start_percent=5,
                    end_percent=45,
                )

            inventory = self.get_workflow_model_inventory(
                workflow_json,
                progress_callback=update_workflow_analysis_progress,
            )
            available_models = inventory.available_models
            all_model_refs = inventory.model_refs
            available_models = normalize_models(available_models)
            all_model_refs = [
                ref
                if isinstance(ref, ModelReference)
                else ModelReference.from_mapping(ref)
                for ref in all_model_refs
            ]

            # Create category-scoped and fallback lookups for full paths by filename/relative path
            from ..type_utils import get_category_folder_keys, normalize_category_token

            path_by_filename: dict[str, str] = {}
            path_by_category_and_name: dict[tuple[str, str], str] = {}

            def _category_lookup_keys(cat_value: str) -> list[str]:
                token = normalize_category_token(cat_value)
                if not token or token == "unknown":
                    return []
                keys = list(get_category_folder_keys(cat_value))
                if token not in keys:
                    keys.insert(0, token)
                return keys

            def _index_local_path(cat_value: str, raw_name: str, full_path: str) -> None:
                if not raw_name or not full_path:
                    return
                filename = self.get_filename_from_path(raw_name)
                normalized_raw = raw_name.replace("\\", "/")
                filename_no_ext = (
                    filename.rsplit(".", 1)[0] if "." in filename else ""
                )
                candidates = [raw_name]
                if normalized_raw != raw_name:
                    candidates.append(normalized_raw)
                if filename and filename not in candidates:
                    candidates.append(filename)
                if filename_no_ext and filename_no_ext not in candidates:
                    candidates.append(filename_no_ext)

                for cat_key in _category_lookup_keys(cat_value):
                    for key in candidates:
                        path_by_category_and_name.setdefault(
                            (cat_key, key), full_path
                        )

                path_by_filename.setdefault(raw_name, full_path)
                if normalized_raw != raw_name:
                    path_by_filename.setdefault(normalized_raw, full_path)
                if filename:
                    path_by_filename.setdefault(filename, full_path)
                if filename_no_ext:
                    path_by_filename.setdefault(filename_no_ext, full_path)

            def _resolve_local_path(
                cat_value: str,
                *names: str,
                preferred_full_path: str | None = None,
            ) -> str | None:
                if preferred_full_path:
                    return preferred_full_path
                lookup_names: list[str] = []
                for raw in names:
                    if not raw:
                        continue
                    for variant in (
                        raw,
                        raw.replace("\\", "/"),
                        self.get_filename_from_path(raw),
                    ):
                        if variant and variant not in lookup_names:
                            lookup_names.append(variant)
                    base = self.get_filename_from_path(raw)
                    if "." in base:
                        no_ext = base.rsplit(".", 1)[0]
                        if no_ext and no_ext not in lookup_names:
                            lookup_names.append(no_ext)

                for cat_key in _category_lookup_keys(cat_value):
                    for key in lookup_names:
                        hit = path_by_category_and_name.get((cat_key, key))
                        if hit:
                            return hit

                for key in lookup_names:
                    hit = path_by_filename.get(key)
                    if hit:
                        return hit
                return None

            total_local_models = len(available_models)
            update_loaded_progress(
                "indexing",
                f"Indexing {total_local_models} local models...",
                percent=45,
                current=0,
                total=total_local_models,
            )
            for index, model_info in enumerate(available_models, start=1):
                rel_path = model_info.relative_path
                if rel_path:
                    _index_local_path(
                        getattr(model_info, "category", "") or "",
                        rel_path,
                        model_info.path,
                    )

                if (
                    total_local_models
                    and (index == total_local_models or index % 250 == 0)
                ):
                    update_loaded_progress(
                        "indexing",
                        f"Indexing local model {index} of {total_local_models}",
                        percent=interpolate_percent(
                            45, 55, index, total_local_models
                        ),
                        current=index,
                        total=total_local_models,
                    )

            # Also use folder_paths.get_full_path() to get paths
            try:
                import folder_paths
            except Exception:
                folder_paths = None

            folder_categories = [
                "loras",
                "checkpoints",
                "vae",
                "controlnet",
                "upscale_models",
            ]
            if folder_paths:
                for index, category_name in enumerate(folder_categories, start=1):
                    update_loaded_progress(
                        "indexing",
                        f"Reading {category_name} model list...",
                        percent=interpolate_percent(
                            55, 65, index - 1, len(folder_categories)
                        ),
                        current=index - 1,
                        total=len(folder_categories),
                    )
                    try:
                        filenames = normalize_string_values(
                            folder_paths.get_filename_list(category_name)
                        )
                        for filename in filenames:
                            full_path = folder_paths.get_full_path(
                                category_name, filename
                            )
                            if full_path:
                                _index_local_path(
                                    category_name, filename, full_path
                                )
                    except Exception:
                        pass

            # Also extract from node.properties.models
            node_contexts = list(
                iter_workflow_nodes_with_scope(workflow_json)
            )
            nodes = [context.node for context in node_contexts]
            node_scopes = {
                id(context.node): {
                    "subgraph_id": context.subgraph_id,
                    "subgraph_name": context.subgraph_name,
                    "is_top_level": context.is_top_level,
                }
                for context in node_contexts
                if isinstance(context.node, dict)
            }

            def get_node_scope(node):
                return node_scopes.get(
                    id(node),
                    {
                        "subgraph_id": "",
                        "subgraph_name": "",
                        "is_top_level": True,
                    },
                )

            def node_matches_ref(node, ref: ModelReference):
                if not isinstance(node, dict):
                    return False
                if str(node.get("id")) != str(ref.node_id):
                    return False
                scope = get_node_scope(node)
                if scope["is_top_level"] != (
                    ref.is_top_level is not False
                ):
                    return False
                if not scope["is_top_level"]:
                    return str(scope["subgraph_id"]) == str(ref.subgraph_id or "")
                return True

            def has_explicit_model_widget_ref(node):
                """Return whether the node already exposes a normal model widget."""
                return any(
                    node_matches_ref(node, ref)
                    and ref.widget_index is not None
                    and not ref.extra_value("is_urn", False)
                    for ref in all_model_refs
                )

            # Collect all loaded models with their values
            workflow_urls = extract_workflow_urls(workflow_json)
            workflow_hashes = extract_workflow_hash_metadata(workflow_json)
            sidecar_cache: dict[str, dict] = {}
            loaded_models = []
            total_refs = len(all_model_refs)
            update_loaded_progress(
                "building",
                "Building loaded models list...",
                percent=65,
                current=0,
                total=total_refs,
            )

            # Process each model reference from analyze_workflow_models
            for index, ref in enumerate(all_model_refs, start=1):
                if total_refs and (
                    index == total_refs or index % 50 == 0
                ):
                    update_loaded_progress(
                        "building",
                        f"Building loaded model {index} of {total_refs}",
                        percent=interpolate_percent(65, 94, index, total_refs),
                        current=index,
                        total=total_refs,
                    )

                original_path = ref.original_path
                node_id = ref.node_id
                widget_index = ref.widget_index
                node_type = ref.node_type
                category = ref.category or "unknown"

                # Determine model name and strength
                model_name = self.get_filename_from_path(original_path)
                strength = None

                if (
                    ref.extra_value("strength") is None
                    and category in {"lora", "loras"}
                ):
                    for node in nodes:
                        if node_matches_ref(node, ref):
                            strength = get_lora_model_strength(
                                node,
                                widget_index,
                            )
                            break

                if ref.extra_value("strength") is not None:
                    strength = ref.extra_value("strength")

                model_name, strength = self.adapt_custom_node_loaded_model(
                    ref,
                    model_name,
                    strength,
                )

                # Check if model exists locally
                exists = ref.exists

                # If URN, resolve to display name
                if ref.extra_value("is_urn"):
                    urn = ref.extra_value("urn") or {}
                    # Use model name from URN as display name
                    model_name = (
                        f"urn:{urn.get('type', 'model')}:{urn.get('model_id')}"
                    )
                    category = urn.get("type", category)
                    if category in URN_TYPE_MAP:
                        category = URN_TYPE_MAP[category]

                resolved_path = _resolve_local_path(
                    category,
                    original_path,
                    model_name,
                    preferred_full_path=ref.extra_value("full_path"),
                )
                node_url_info = {}
                for node in nodes:
                    if not node_matches_ref(node, ref):
                        continue
                    props = node.get("properties")
                    if not isinstance(props, dict):
                        continue
                    models_prop = props.get("models")
                    if not isinstance(models_prop, list):
                        continue
                    for m_info in models_prop:
                        if not isinstance(m_info, dict):
                            continue
                        m_name = str(m_info.get("name") or "")
                        m_url = str(m_info.get("url") or "").strip()
                        if m_url and m_name in {
                            original_path,
                            model_name,
                            self.get_filename_from_path(original_path),
                        }:
                            normalized_url = normalize_workflow_download_url(m_url)
                            if normalized_url:
                                node_url_info = {"url": normalized_url}
                                break
                    if node_url_info:
                        break
                url_info = (
                    node_url_info
                    or get_workflow_url_info_for_filename(workflow_urls, model_name)
                    or get_workflow_url_info_for_filename(
                        workflow_urls,
                        self.get_filename_from_path(original_path),
                    )
                    or {}
                )
                hash_info = get_workflow_hash_info_for_ref(workflow_hashes, ref) or {}
                sidecar = {}
                if resolved_path:
                    sidecar = sidecar_cache.get(resolved_path)
                    if sidecar is None:
                        sidecar = get_local_model_sidecar_info(resolved_path)
                        sidecar_cache[resolved_path] = sidecar

                entry = {
                    "name": model_name,
                    "category": category,
                    "node_id": node_id,
                    "widget_index": widget_index,
                    "widget_name": ref.extra_value("widget_name", ""),
                    "node_type": node_type,
                    "node_title": ref.extra_value("node_title", ""),
                    "subgraph_id": ref.subgraph_id or "",
                    "subgraph_name": ref.extra_value("subgraph_name") or "",
                    "is_top_level": ref.is_top_level is not False,
                    "locate_node_id": ref.extra_value("locate_node_id"),
                    "locate_node_type": ref.extra_value("locate_node_type", ""),
                    "locate_node_title": ref.extra_value("locate_node_title", ""),
                    "locate_subgraph_id": (
                        ref.extra_value("locate_subgraph_id") or ""
                    ),
                    "locate_subgraph_name": (
                        ref.extra_value("locate_subgraph_name") or ""
                    ),
                    "locate_is_top_level": (
                        ref.extra_value("locate_is_top_level") is not False
                    ),
                    "locate_via_promoted_widget": ref.extra_value(
                        "locate_via_promoted_widget", False
                    ),
                    "exists": exists,
                    "strength": strength,
                    "original_path": original_path,
                    "is_urn": ref.extra_value("is_urn", False),
                    "custom_node_adapter": ref.extra_value(
                        "custom_node_adapter"
                    ),
                    "custom_node_original_identity": ref.extra_value(
                        "custom_node_original_identity"
                    ),
                    "nested_key": ref.extra_value("nested_key"),
                    "promoted_widget_name": ref.extra_value(
                        "promoted_widget_name"
                    ),
                    "active": ref.extra_value("active"),
                    "connected": ref.extra_value("connected", True),
                    "resolved_path": resolved_path,
                }
                if url_info.get("url"):
                    entry["workflow_url"] = url_info["url"]
                workflow_sha = normalize_sha256(hash_info.get("sha256"))
                if workflow_sha:
                    entry["workflow_sha256"] = workflow_sha
                if sidecar.get("sha256"):
                    entry["sha256"] = sidecar["sha256"]
                if sidecar.get("download_url"):
                    entry["download_url"] = sidecar["download_url"]
                if sidecar.get("source_url"):
                    entry["source_url"] = sidecar["source_url"]
                if sidecar.get("source"):
                    entry["source"] = sidecar["source"]
                if sidecar.get("url_source"):
                    entry["url_source"] = sidecar["url_source"]

                loaded_models.append(entry)

            # Also check node.properties.models for embedded models
            total_nodes = len(nodes)
            for node_index, node in enumerate(nodes, start=1):
                if total_nodes and (
                    node_index == total_nodes or node_index % 50 == 0
                ):
                    update_loaded_progress(
                        "embedded",
                        "Checking embedded model metadata...",
                        percent=interpolate_percent(
                            94, 98, node_index, total_nodes
                        ),
                        current=node_index,
                        total=total_nodes,
                    )

                node_type = node.get("type", "")
                if has_explicit_model_widget_ref(node):
                    # Standard loaders persist stale/default entries in
                    # properties.models. The analyzed widget reference is the
                    # authoritative active model for nodes with an explicit
                    # model widget; keep properties.models as a fallback for
                    # nodes that do not expose one.
                    continue

                properties = node.get("properties", {})
                if not isinstance(properties, dict):
                    properties = {}
                models_list = properties.get("models", [])
                if not isinstance(models_list, list):
                    models_list = []

                for model_info in models_list:
                    if isinstance(model_info, dict):
                        name = model_info.get("name", "")
                        directory = model_info.get("directory", "")
                        node_scope = get_node_scope(node)

                        if name:
                            model_filename = self.get_filename_from_path(name)
                            node_id_str = str(node.get("id"))
                            subgraph_id_str = str(node_scope["subgraph_id"] or "")
                            # Check if this model is already in loaded_models
                            existing = next(
                                (
                                    model
                                    for model in loaded_models
                                    if model.get("original_path") == name
                                    or (
                                        str(model.get("node_id")) == node_id_str
                                        and str(model.get("subgraph_id") or "")
                                        == subgraph_id_str
                                        and self.get_filename_from_path(
                                            model.get("original_path", "")
                                        )
                                        == model_filename
                                    )
                                ),
                                None,
                            )
                            if not existing:
                                embedded_category = directory or "checkpoints"
                                resolved_path = _resolve_local_path(
                                    embedded_category,
                                    name,
                                    model_filename,
                                )
                                loaded_models.append(
                                    {
                                        "name": model_filename,
                                        "category": embedded_category,
                                        "node_id": node.get("id"),
                                        "widget_index": None,
                                        "node_type": node_type,
                                        "node_title": node.get("title", ""),
                                        "subgraph_id": node_scope["subgraph_id"],
                                        "subgraph_name": node_scope[
                                            "subgraph_name"
                                        ],
                                        "is_top_level": node_scope[
                                            "is_top_level"
                                        ],
                                        "exists": bool(resolved_path),
                                        "strength": None,
                                        "original_path": name,
                                        "is_urn": False,
                                        "resolved_path": resolved_path,
                                    }
                                )

            update_loaded_progress(
                "finalizing",
                "Loaded models ready",
                percent=99,
                current=len(loaded_models),
                total=len(loaded_models),
            )
            return {
                "loaded_models": loaded_models,
                "total": len(loaded_models),
            }

        update_loaded_progress(
            "starting",
            "Preparing loaded model scan...",
            percent=0,
            status="starting",
            current=0,
            total=0,
        )

        try:
            result = await self.asyncio.to_thread(build_loaded_models_response)
        except Exception as error:
            update_loaded_progress(
                "error",
                str(error),
                percent=100,
                status="error",
                current=0,
                total=0,
            )
            self.extension.logger.error(
                f"Model Resolver loaded models error: {error}", exc_info=True
            )
            return self.web.json_response({"error": str(error)}, status=500)

        update_loaded_progress(
            "completed",
            "Loaded models ready",
            percent=100,
            status="completed",
            current=result.get("total", 0),
            total=result.get("total", 0),
        )
        return self.web.json_response(result)

    async def get_loaded_models_progress(self, request):
        """Get loaded models inspection progress."""
        return self.get_progress_response(
            self.extension.loaded_progress,
            request,
            param_name="loaded_id",
            not_found_payload={
                "status": "unknown",
                "stage": "unknown",
                "message": "No loaded models progress available",
                "percent": 0,
                "current": 0,
                "total": 0,
            },
        )
