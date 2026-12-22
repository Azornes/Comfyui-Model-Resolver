"""Backend adapter for H3-Video-LoRA-Loader-for-Image stack nodes.

``H3VideoLoraStackForImage`` (display name "H3 Image LoRA Stack") stores its
rows in a multiline JSON string widget named ``loras`` at widget index 0::

    [{"enabled": true, "name": "folder/my_lora.safetensors", "strength": 1.0}]

Unlike LoraManager, ``name`` keeps the ComfyUI ``loras`` relative path and
file extension (matching ``LoraLoaderModelOnly``).
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..contracts import CustomNodeMetadata, ModelReference, ResolvedModel
from ..log_system import create_module_logger
from ..path_utils import get_filename_from_path
from .base import CustomNodeIntegrationInfo, CustomNodeModelAdapter

log = create_module_logger(__name__)

ADAPTER_ID = "h3-lora-stack"
NODE_TYPES = ("H3VideoLoraStackForImage",)
LORAS_WIDGET_INDEX = 0


def _load_rows(value: Any) -> Tuple[Optional[List[Dict[str, Any]]], bool]:
    """Return (row_list, stored_as_string) for the serialized loras widget."""
    if isinstance(value, list):
        return value, False
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return [], True
        try:
            parsed = json.loads(text)
        except ValueError:
            return None, True
        return (parsed if isinstance(parsed, list) else None), True
    return None, False


def _dump_rows(rows: List[Dict[str, Any]]) -> str:
    """Serialize rows in the compact JSON format written by web/stack.js."""
    return json.dumps(rows, separators=(",", ":"), ensure_ascii=False)


def _is_row_enabled(row: Dict[str, Any]) -> bool:
    enabled = row.get("enabled", True)
    if enabled is False:
        return False
    if isinstance(enabled, (int, float)) and enabled == 0:
        return False
    return not (
        isinstance(enabled, str)
        and enabled.strip().lower() in ("false", "0", "off", "disable", "disabled")
    )


def _row_strength(row: Dict[str, Any]) -> float:
    try:
        return float(row.get("strength", 1.0))
    except (TypeError, ValueError):
        return 1.0


def _row_name(row: Any) -> str:
    if not isinstance(row, dict):
        return ""
    name = str(row.get("name") or "").strip()
    return "" if name.lower() == "none" else name


def analyze_references(
    node: Dict[str, Any],
    available_models: Optional[List[ResolvedModel]] = None,
    *,
    is_active: bool,
    get_widget_name_hint: Callable[[Dict[str, Any], int], str],
) -> Optional[List[ModelReference]]:
    """Extract active, non-zero LoRA references from the JSON stack widget."""
    widgets_values = node.get("widgets_values")
    if not isinstance(widgets_values, list) or not widgets_values:
        return []

    rows, _ = _load_rows(widgets_values[LORAS_WIDGET_INDEX])
    if rows is None:
        log.warning(
            f"H3 Image LoRA Stack node #{node.get('id')} has invalid JSON in loras widget; ignoring."
        )
        return []

    from ..workflow.references import try_resolve_model_path

    node_id = node.get("id")
    node_type = node.get("type", "")
    node_title = str(node.get("title", "") or "").strip()
    widget_name = get_widget_name_hint(node, LORAS_WIDGET_INDEX) or "loras"
    references: List[ModelReference] = []

    for row in rows:
        if not isinstance(row, dict):
            continue
        name = _row_name(row)
        if not name:
            continue
        enabled = _is_row_enabled(row)
        strength = _row_strength(row)
        is_row_active = enabled and strength != 0.0

        resolved = try_resolve_model_path(
            name,
            ["loras"],
            available_models=available_models,
        )
        if resolved:
            category, full_path = resolved
            exists = os.path.exists(full_path) if full_path else False
        else:
            category = "loras"
            full_path = None
            exists = False

        # Skip missing disabled/zero-strength rows so they are not flagged in
        # Missing Models, while keeping existing disabled rows for Loaded Models
        # (Inactive) and node popover/context menu inspection.
        if not is_row_active and not exists:
            continue

        log.debug(f"H3 LoRA stack entry {name}: exists={exists}, active={is_row_active}, path={full_path}")
        references.append(
            ModelReference.from_mapping(
                {
                    "node_id": node_id,
                    "node_type": node_type,
                    "widget_index": LORAS_WIDGET_INDEX,
                    "widget_name": widget_name,
                    "original_path": name,
                    "name": name,
                    "strength": strength,
                    "active": is_row_active,
                    "node_title": node_title,
                    "category": category or "loras",
                    "category_hints": ["loras"],
                    "folder_key_hints": ["loras"],
                    "full_path": full_path,
                    "exists": exists,
                    "is_urn": False,
                    "custom_node_adapter": ADAPTER_ID,
                    "custom_node_original_identity": name,
                    "connected": bool(is_active),
                }
            )
        )

    return references


def has_potential_reference(node: Dict[str, Any]) -> bool:
    """Return whether the serialized H3 stack contains at least one named LoRA."""
    widgets_values = node.get("widgets_values")
    if not isinstance(widgets_values, list) or not widgets_values:
        return False
    rows, _ = _load_rows(widgets_values[LORAS_WIDGET_INDEX])
    if not rows:
        return False
    return any(_row_name(row) for row in rows)


def _resolve_target_name(resolved_model: ResolvedModel) -> str:
    if resolved_model.relative_path:
        return resolved_model.relative_path
    if resolved_model.path and os.path.isabs(resolved_model.path):
        from ..workflow_updater import (
            convert_to_relative_path,
            get_base_directory_for_model,
        )

        base_dir = get_base_directory_for_model(resolved_model, "loras")
        return convert_to_relative_path(resolved_model.path, "loras", base_dir)
    return resolved_model.filename or resolved_model.path or ""


def update_model_path(
    node: Dict[str, Any],
    widget_index: int,
    resolved_model: Optional[ResolvedModel],
    metadata: CustomNodeMetadata,
) -> Optional[bool]:
    """Update matching LoRA row names inside the serialized H3 stack widget."""
    if metadata.adapter_id != ADAPTER_ID or widget_index != LORAS_WIDGET_INDEX:
        return None

    original_name = str(metadata.original_identity or "").strip()
    if not original_name or resolved_model is None:
        return False

    new_name = _resolve_target_name(resolved_model)
    if not new_name:
        return False

    widgets_values = node.get("widgets_values")
    if not isinstance(widgets_values, list) or not widgets_values:
        return False

    rows, stored_as_string = _load_rows(widgets_values[LORAS_WIDGET_INDEX])
    if rows is None:
        log.warning("H3 Image LoRA Stack loras widget could not be parsed")
        return False

    original_norm = original_name.replace("\\", "/").lower()
    updated = 0
    for row in rows:
        current = _row_name(row)
        if current and current.replace("\\", "/").lower() == original_norm:
            row["name"] = new_name
            updated += 1

    if not updated:
        log.warning(
            f"'{original_name}' was not found in H3 Image LoRA Stack rows"
        )
        return False

    serialized = _dump_rows(rows) if stored_as_string else rows
    widgets_values[LORAS_WIDGET_INDEX] = serialized

    named_values = node.get("widgets_values_named")
    if isinstance(named_values, dict) and "loras" in named_values:
        named_values["loras"] = serialized if stored_as_string else [
            dict(row) if isinstance(row, dict) else row for row in rows
        ]

    log.info(f"Updated H3 Image LoRA Stack model: {original_name} -> {new_name}")
    return True


def _set_rows(
    node: Dict[str, Any],
    rows: List[Dict[str, Any]],
    stored_as_string: bool,
) -> None:
    widgets_values = node.get("widgets_values")
    if not isinstance(widgets_values, list) or not widgets_values:
        return
    serialized = _dump_rows(rows) if stored_as_string else rows
    widgets_values[LORAS_WIDGET_INDEX] = serialized

    named_values = node.get("widgets_values_named")
    if isinstance(named_values, dict) and "loras" in named_values:
        named_values["loras"] = serialized if stored_as_string else [
            dict(row) if isinstance(row, dict) else row for row in rows
        ]


def append_model(
    node: Dict[str, Any],
    widget_index: int,
    resolved_model: Optional[ResolvedModel],
    _metadata: CustomNodeMetadata,
    *,
    strength: float = 1.0,
    active: bool = True,
) -> Optional[bool]:
    """Append a new LoRA row inside the serialized H3 stack widget."""
    if widget_index != LORAS_WIDGET_INDEX or resolved_model is None:
        return False

    new_name = _resolve_target_name(resolved_model)
    if not new_name:
        return False

    widgets_values = node.get("widgets_values")
    if not isinstance(widgets_values, list) or not widgets_values:
        return False

    rows, stored_as_string = _load_rows(widgets_values[LORAS_WIDGET_INDEX])
    if rows is None:
        log.warning("H3 Image LoRA Stack loras widget could not be parsed")
        return False

    rows.append({"enabled": bool(active), "name": new_name, "strength": strength})
    _set_rows(node, rows, stored_as_string)

    log.info(f"Appended H3 Image LoRA Stack model: {new_name}")
    return True


def should_skip_existing(reference: ModelReference) -> bool:
    """Existing stack entries do not require matching or relinking."""
    return reference.exists is True


def adapt_loaded_model(
    reference: ModelReference,
    model_name: str,
    strength: Any,
) -> Tuple[str, Any]:
    """Keep filename display name and include the row strength."""
    display_name = model_name or get_filename_from_path(
        reference.extra_value("name", "") or reference.original_path
    )
    return display_name, reference.extra_value("strength", strength)


ADAPTER = CustomNodeModelAdapter(
    adapter_id=ADAPTER_ID,
    node_types=NODE_TYPES,
    category_hint="loras",
    widget_categories={LORAS_WIDGET_INDEX: "loras"},
    analyze_references=analyze_references,
    has_potential_reference=has_potential_reference,
    update_model_path=update_model_path,
    append_model=append_model,
    should_skip_existing=should_skip_existing,
    adapt_loaded_model=adapt_loaded_model,
    integration_info=CustomNodeIntegrationInfo(
        display_name="H3 Video / Image LoRA Loader",
        package_name="H3-Video-LoRA-Loader-for-Image",
        repo_url="https://github.com/DeepNeuralNerd/H3-Video-LoRA-Loader-for-Image",
        summary=(
            "Supports H3 multi-LoRA stacks and single LoRA loader nodes in video & image workflows."
        ),
        extra_node_types=("H3VideoLoraForImage",),
        supports=(
            "Missing Models detection and workflow relinking",
            "Loaded Models (active, inactive, and live strength updates)",
            "Selection toolbox (M) popover and node header context menu",
            "Metadata Transfer (Replace, Merge / Add, Replace + Add)",
            "Companion single-LoRA node (H3VideoLoraForImage) with zero-strength skip",
        ),
        limitations=(
            "Row right-click opens H3's built-in row menu; use the node header or M button for Model Resolver actions.",
            "Applying a relink automatically refreshes the node's LoRA rows in ComfyUI.",
            "Disabled rows whose files are missing on disk are hidden from Missing Models.",
        ),
    ),
)
