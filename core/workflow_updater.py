"""
Workflow Updater Module

Updates workflow JSON by replacing model paths in nodes.
"""

import os
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from .contracts import Resolution, ResolvedModel
from .custom_nodes import (
    append_custom_node_model,
    update_custom_node_model_path,
)
from .log_system import create_module_logger
from .network_utils import strip_secrets

log = create_module_logger(__name__)
from .path_utils import (
    get_filename_from_path,
    is_path_within,
    normalize_folder_path_values,
    normalize_string_values,
)


def convert_to_relative_path(
    absolute_path: str, category: str, base_directory: str = None
) -> str:
    """
    Convert an absolute path to a relative path for workflow storage.

    This should match the format that ComfyUI's get_filename_list() returns,
    which uses relative paths from the category base directory with forward slashes.

    Args:
        absolute_path: Full absolute path to the model file
        category: Model category (e.g., 'checkpoints', 'loras')
        base_directory: Optional base directory for the category

    Returns:
        Relative path (filename or subfolder/filename) suitable for workflow storage
        This MUST match the format ComfyUI uses for validation
    """
    if not absolute_path or not os.path.isabs(absolute_path):
        # Already relative or empty - return as-is (keep OS-native separators)
        # Don't normalize path separators - must match ComfyUI's format exactly
        return absolute_path

    # Use folder_paths.get_filename_list to find the exact format ComfyUI expects
    # CRITICAL: ComfyUI uses OS-native path separators (backslashes on Windows, forward slashes on Unix)
    # We must return the EXACT format from get_filename_list, not a normalized version
    try:
        import folder_paths

        # Get all available filenames for this category
        # This returns paths with OS-native separators (backslashes on Windows)
        available_filenames = normalize_string_values(
            folder_paths.get_filename_list(category)
        )

        # Try to find a matching entry in ComfyUI's list
        # Compare by finding the file that resolves to our absolute path
        for filename in available_filenames:
            try:
                full_path = folder_paths.get_full_path(category, filename)
                if full_path and os.path.normpath(full_path) == os.path.normpath(
                    absolute_path
                ):
                    # Found exact match - return ComfyUI's format EXACTLY as-is
                    # This includes OS-native path separators
                    return filename
            except Exception:
                continue
    except Exception:
        # Fall back to manual calculation if folder_paths not available
        pass

    # If base_directory is provided, calculate relative to it
    # IMPORTANT: Use OS-native path separators (don't normalize to forward slashes)
    # ComfyUI expects paths with backslashes on Windows, forward slashes on Unix
    if base_directory:
        try:
            relative_path = os.path.relpath(absolute_path, base_directory)
            # DO NOT normalize path separators - use OS-native format
            # This matches what ComfyUI's recursive_search returns
            return relative_path
        except ValueError:
            # Paths are on different drives (Windows) or can't be relativized
            # Fall back to just filename
            pass

    # Fallback: return just the filename
    return get_filename_from_path(absolute_path)


def get_base_directory_for_model(
    model: ResolvedModel, category: str
) -> Optional[str]:
    """
    Get the base directory for a model based on its metadata.

    Args:
        model: Typed local model with optional base directory and path
        category: Model category

    Returns:
        Base directory path if found, None otherwise
    """
    if model.base_directory:
        return model.base_directory

    # If we have the full path, try to find the category base directory
    if model.path:
        full_path = model.path
        try:
            # Import here to avoid circular dependency
            import folder_paths

            # Try to get category directories
            if category in folder_paths.folder_names_and_paths:
                category_paths = normalize_folder_path_values(
                    folder_paths.get_folder_paths(category)
                )
                # Find which base directory this path belongs to
                for base_dir in category_paths:
                    if is_path_within(full_path, base_dir):
                        return base_dir
        except Exception:
            pass

    return None


def _find_workflow_node(
    workflow: Dict[str, Any],
    resolution: Resolution,
) -> Optional[Dict[str, Any]]:
    """Locate the serialized node targeted by a Resolution (top-level or subgraph)."""
    if not isinstance(workflow, dict):
        return None

    node_id = resolution.node_id
    subgraph_id = resolution.subgraph_id
    is_top_level = resolution.is_top_level

    search_in_subgraph = False
    if is_top_level is False:
        search_in_subgraph = True
    elif is_top_level is True:
        search_in_subgraph = False
    elif subgraph_id:
        nodes = workflow.get("nodes", [])
        if not any(str(n.get("id")) == str(node_id) for n in nodes):
            search_in_subgraph = True

    if search_in_subgraph:
        definitions = workflow.get("definitions", {})
        subgraphs = definitions.get("subgraphs", [])
        for subgraph in subgraphs:
            if subgraph.get("id") == subgraph_id:
                for n in subgraph.get("nodes", []):
                    if str(n.get("id")) == str(node_id):
                        return n
                return None
    else:
        for n in workflow.get("nodes", []):
            if str(n.get("id")) == str(node_id):
                return n

    return None


def update_model_path(workflow: Dict[str, Any], resolution: Resolution) -> bool:
    """
        Update a single model path in a workflow node, supporting both top-level and subgraph nodes.

        Args:
            workflow: Workflow JSON dictionary
            resolution: Validated typed workflow resolution

    Returns:
            True if update was successful, False otherwise
    """
    try:
        resolution.validate()
    except ValueError as exc:
        log.warning(f"Invalid workflow resolution: {exc}")
        return False

    node_id = resolution.node_id
    widget_index = resolution.widget_index
    resolved_path = resolution.resolved_path or (
        resolution.resolved_model.path if resolution.resolved_model else ""
    )
    category = resolution.category
    base_directory = resolution.base_directory
    subgraph_id = resolution.subgraph_id
    is_top_level = resolution.is_top_level
    resolved_model_contract = resolution.resolved_model
    metadata = resolution.custom_node_metadata

    node = _find_workflow_node(workflow, resolution)

    if not node:
        location = f"subgraph {subgraph_id}" if subgraph_id else "top-level"
        log.warning(f"Node {node_id} not found in {location}")
        return False

    widgets_values = node.get("widgets_values", [])
    if not isinstance(widgets_values, list):
        widgets_values = []
        node["widgets_values"] = widgets_values

    if widget_index >= len(widgets_values):
        can_extend_promoted_input = bool(
            is_top_level is True
            and resolution.promoted_widget_name
        )
        if can_extend_promoted_input:
            widgets_values.extend([None] * (widget_index + 1 - len(widgets_values)))
        else:
            log.warning(f"Widget index {widget_index} out of range for node {node_id}")
            return False

    if widget_index < 0:
        log.warning(f"Widget index {widget_index} out of range for node {node_id}")
        return False

    # Get category from resolved_model if not provided
    if not category and resolved_model_contract:
        category = resolved_model_contract.category

    if resolution.operation == "add":
        effective_model = resolved_model_contract
        if effective_model is None and resolved_path:
            effective_model = ResolvedModel(
                path=resolved_path if os.path.isabs(resolved_path) else "",
                filename=get_filename_from_path(resolved_path),
                relative_path="" if os.path.isabs(resolved_path) else resolved_path,
                category=category or "",
                base_directory=base_directory or "",
            )
        append_result = append_custom_node_model(
            node,
            widget_index,
            effective_model,
            metadata,
        )
        return bool(append_result)

    custom_update_result = update_custom_node_model_path(
        node,
        widget_index,
        resolved_model_contract,
        metadata,
    )
    if custom_update_result is not None:
        return custom_update_result

    # Standard handling: convert absolute path to relative path for workflow storage
    # IMPORTANT: Use the category from resolved_model, not the original missing model category
    # This ensures we use the correct category for validation
    if os.path.isabs(resolved_path):
        # Use category from resolved_model for path conversion
        effective_category = category
        if resolved_model_contract and resolved_model_contract.category:
            effective_category = resolved_model_contract.category

        relative_path = convert_to_relative_path(
            resolved_path, effective_category, base_directory
        )
    else:
        relative_path = resolved_path

    # Update the widget value
    # Handle model references stored inside dictionary widget values.
    nested_key = resolution.nested_key
    if nested_key and isinstance(widgets_values[widget_index], dict):
        widgets_values[widget_index][nested_key] = relative_path
        log.debug(
            f"Updated node {node_id}, widget {widget_index}[{nested_key}] to: {relative_path}"
        )
    else:
        widgets_values[widget_index] = relative_path
        log.debug(f"Updated node {node_id}, widget {widget_index} to: {relative_path}")

    # Some ComfyUI UI workflows keep a named mirror alongside the positional
    # widgets array. Keep it in sync so promoted subgraph values do not appear
    # to revert on the next workflow analysis.
    named_values = node.get("widgets_values_named")
    if isinstance(named_values, dict):
        named_widget = resolution.promoted_widget_name
        if not named_widget and resolution.reference:
            named_widget = resolution.reference.extra_value("widget_name")
        if not named_widget:
            named_keys = list(named_values)
            if 0 <= widget_index < len(named_keys):
                named_widget = named_keys[widget_index]
        if named_widget:
            named_value = named_values.get(named_widget)
            if nested_key and isinstance(named_value, dict):
                named_value[nested_key] = relative_path
            else:
                named_values[named_widget] = relative_path
    return True


def update_workflow_nodes(
    workflow: Dict[str, Any], resolutions: List[Resolution]
) -> Dict[str, Any]:
    """
    Apply multiple model path changes to a workflow.

    Args:
        workflow: Workflow JSON dictionary (will be modified in place)
        resolutions: Validated typed workflow resolutions.

    Returns:
        Updated workflow dictionary (same reference, modified in place)
    """
    updated_count = 0

    for resolution in resolutions:
        try:
            resolution.validate()
        except ValueError as exc:
            log.warning(f"Skipping invalid workflow resolution: {exc}")
            continue

        # Try to get base_directory from the typed local model if not explicit.
        if not resolution.base_directory and resolution.resolved_model:
            base_directory = get_base_directory_for_model(
                resolution.resolved_model,
                resolution.category or "",
            )
            resolution = resolution.with_base_directory(base_directory)

        success = update_model_path(workflow, resolution)

        if success:
            updated_count += 1

    log.info(f"Updated {updated_count} model paths in workflow")
    return workflow


def _clean_public_model_url(candidate: Any) -> str:
    text = str(candidate or "").strip()
    if not text:
        return ""
    try:
        parsed = urlparse(text)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    return strip_secrets(text)


def _resolve_model_link_for_resolution(resolution: Resolution) -> str:
    """Return a clean public download URL from resolved model metadata, local sidecar, or matching reference."""
    model_candidates: List[Any] = []
    if resolution.resolved_model:
        model_candidates.extend(
            (
                resolution.resolved_model.extra_value("download_url"),
                resolution.resolved_model.extra_value("url"),
            )
        )

    for candidate in model_candidates:
        cleaned = _clean_public_model_url(candidate)
        if cleaned:
            return cleaned

    resolved_path = resolution.resolved_path or (
        resolution.resolved_model.path if resolution.resolved_model else ""
    )
    if resolved_path and os.path.isfile(resolved_path):
        try:
            from .resolver import get_local_model_sidecar_info

            sidecar = get_local_model_sidecar_info(
                resolved_path,
                model=resolution.resolved_model,
            )
            for key in ("download_url", "url", "source_url"):
                cleaned = _clean_public_model_url(sidecar.get(key))
                if cleaned:
                    return cleaned
        except Exception as exc:
            log.debug(f"Could not read sidecar link for {resolved_path}: {exc}")

    if resolution.reference:
        cleaned_download = _clean_public_model_url(
            resolution.reference.extra_value("download_url")
        )
        if cleaned_download:
            return cleaned_download

        # Only reuse the previous workflow_url when resolving to the same model filename;
        # never stamp a replaced missing model's stale link onto a different local model.
        old_basename = os.path.basename(
            str(resolution.reference.original_path or "").replace("\\", "/")
        ).lower()
        new_basename = os.path.basename(
            str(
                resolved_path
                or (
                    resolution.resolved_model.relative_path
                    or resolution.resolved_model.filename
                    if resolution.resolved_model
                    else ""
                )
            ).replace("\\", "/")
        ).lower()
        if old_basename and new_basename and old_basename == new_basename:
            cleaned_wf_url = _clean_public_model_url(
                resolution.reference.extra_value("workflow_url")
            )
            if cleaned_wf_url:
                return cleaned_wf_url

    return ""


def sync_workflow_node_model_links(
    workflow: Dict[str, Any],
    resolutions: List[Resolution],
) -> Dict[str, Any]:
    """Update ``node.properties.models`` for resolved nodes when public links are known."""
    if not isinstance(workflow, dict) or not resolutions:
        return workflow

    for resolution in resolutions:
        try:
            resolution.validate()
        except ValueError:
            continue

        node = _find_workflow_node(workflow, resolution)
        if not isinstance(node, dict):
            continue

        resolved_model = resolution.resolved_model
        resolved_path = resolution.resolved_path or (
            resolved_model.path if resolved_model else ""
        )
        effective_category = (
            (resolved_model.category if resolved_model and resolved_model.category else "")
            or resolution.category
            or "checkpoints"
        )
        base_directory = resolution.base_directory
        if not base_directory and resolved_model:
            base_directory = get_base_directory_for_model(
                resolved_model,
                effective_category,
            )

        if os.path.isabs(resolved_path):
            new_name = convert_to_relative_path(
                resolved_path,
                effective_category,
                base_directory,
            )
        else:
            new_name = resolved_path
        if not new_name and resolved_model:
            new_name = resolved_model.relative_path or resolved_model.filename

        old_name = resolution.reference.original_path if resolution.reference else ""
        url = _resolve_model_link_for_resolution(resolution)

        properties = node.get("properties")
        if not isinstance(properties, dict):
            if not url:
                continue
            properties = {}
            node["properties"] = properties

        existing_models = properties.get("models")
        models_list = (
            [dict(item) for item in existing_models if isinstance(item, dict)]
            if isinstance(existing_models, list)
            else []
        )

        # Remove stale entries replaced by this resolution (keep them on append).
        if resolution.operation != "add" and old_name and old_name != new_name:
            models_list = [
                item for item in models_list if item.get("name") != old_name
            ]

        if url and new_name:
            entry = {
                "name": new_name,
                "url": url,
                "directory": effective_category,
            }
            updated = False
            for idx, item in enumerate(models_list):
                if item.get("name") == new_name:
                    models_list[idx] = {**item, **entry}
                    updated = True
                    break
            if not updated:
                models_list.append(entry)

        if models_list:
            properties["models"] = models_list
        elif "models" in properties:
            del properties["models"]

    return workflow
