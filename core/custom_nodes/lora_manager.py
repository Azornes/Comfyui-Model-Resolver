"""Backend adapter for ComfyUI-Lora-Manager loader nodes."""

import os
from copy import deepcopy
from typing import Any, Callable, Dict, List, Optional

from ..contracts import CustomNodeMetadata, ModelReference, ResolvedModel
from ..log_system import create_module_logger
from ..path_utils import get_filename_from_path
from ..type_utils import to_bool
from .base import CustomNodeIntegrationInfo, CustomNodeModelAdapter

log = create_module_logger(__name__)

ADAPTER_ID = "lora-manager"
NODE_TYPES = (
    "LoraLoaderV2",
    "Lora Loader (LoraManager)",
    "Lora Stacker (LoraManager)",
)
LORA_LIST_WIDGET_INDEX = 2
TEXT_WIDGET_INDEX = 1


def analyze_references(
    node: Dict[str, Any],
    available_models: Optional[List[ResolvedModel]] = None,
    *,
    is_active: bool,
    get_widget_name_hint: Callable[[Dict[str, Any], int], str],
) -> Optional[List[ModelReference]]:
    """Extract LoRA references stored in Lora Manager's list widget."""
    widgets_values = node.get("widgets_values", [])
    if len(widgets_values) < 3:
        return None

    from ..scanner import get_model_files

    all_loras = (
        available_models if available_models is not None else get_model_files()
    )
    lora_files = [
        model for model in all_loras if model.category == "loras"
    ]
    lora_lookup: Dict[str, List[ResolvedModel]] = {}
    for lora_file in lora_files:
        filename = lora_file.filename
        if not filename:
            continue
        base_name = os.path.splitext(filename)[0]
        lora_lookup.setdefault(base_name, []).append(lora_file)

    lora_list = widgets_values[LORA_LIST_WIDGET_INDEX]
    if not isinstance(lora_list, list):
        return []

    node_id = node.get("id")
    node_type = node.get("type", "")
    node_title = str(node.get("title", "") or "").strip()
    model_refs: List[ModelReference] = []
    for lora_item in lora_list:
        if not isinstance(lora_item, dict):
            continue

        name = str(lora_item.get("name") or "").strip()
        if not name or name.lower() == "none":
            continue

        raw_active = lora_item.get("active", lora_item.get("enabled", True))
        row_enabled = to_bool(raw_active, True)
        if isinstance(raw_active, str) and raw_active.strip().lower() in (
            "disable",
            "disabled",
        ):
            row_enabled = False
        raw_strength = lora_item.get("strength", 1.0)
        try:
            strength = float(raw_strength)
        except (TypeError, ValueError):
            strength = 1.0
        row_active = row_enabled and strength != 0.0

        lora_exists = False
        lora_full_path = None
        if name in lora_lookup:
            lora_full_path = lora_lookup[name][0].path
            lora_exists = (
                os.path.exists(lora_full_path) if lora_full_path else False
            )
        else:
            for extension in [".safetensors", ".ckpt", ".pt", ".pth"]:
                test_name = name + extension
                if test_name not in lora_lookup:
                    continue
                lora_full_path = lora_lookup[test_name][0].path
                lora_exists = (
                    os.path.exists(lora_full_path) if lora_full_path else False
                )
                if lora_exists:
                    break

        log.debug(f"Lora {name}: exists={lora_exists}, path={lora_full_path}")
        model_refs.append(
            ModelReference.from_mapping(
                {
                    "node_id": node_id,
                    "node_type": node_type,
                    "widget_index": LORA_LIST_WIDGET_INDEX,
                    "widget_name": get_widget_name_hint(
                        node, LORA_LIST_WIDGET_INDEX
                    ),
                    "original_path": name,
                    "name": name,
                    "strength": strength,
                    "active": row_active,
                    "node_title": node_title,
                    "category": "loras",
                    "category_hints": ["loras"],
                    "folder_key_hints": ["loras"],
                    "full_path": lora_full_path,
                    "exists": lora_exists,
                    "is_urn": False,
                    "custom_node_adapter": ADAPTER_ID,
                    "connected": bool(is_active),
                }
            )
        )
    return model_refs


def has_potential_reference(node: Dict[str, Any]) -> bool:
    """Return whether the serialized LoRA list contains a named entry."""
    widgets_values = node.get("widgets_values")
    if not isinstance(widgets_values, list) or len(widgets_values) < 3:
        return False
    lora_list = widgets_values[LORA_LIST_WIDGET_INDEX]
    if not isinstance(lora_list, list):
        return False
    return any(
        isinstance(item, dict) and str(item.get("name") or "").strip()
        for item in lora_list
    )


def _resolve_lora_name(resolved_model: Optional[ResolvedModel]) -> Optional[str]:
    """Return the extensionless LoRA stem expected by Lora Manager."""
    if not resolved_model:
        return None
    raw_name = resolved_model.filename or get_filename_from_path(
        resolved_model.relative_path or resolved_model.path or ""
    )
    if not raw_name:
        return None
    if "." in raw_name:
        raw_name = raw_name.rsplit(".", 1)[0]
    raw_name = raw_name.strip()
    return raw_name or None


def _sync_named_values(node: Dict[str, Any]) -> None:
    """Keep Lora Manager's widgets_values_named mirror aligned with widgets_values."""
    named_values = node.get("widgets_values_named")
    widgets_values = node.get("widgets_values")
    if not isinstance(named_values, dict) or not isinstance(widgets_values, list):
        return
    if (
        len(widgets_values) > TEXT_WIDGET_INDEX
        and "text" in named_values
        and isinstance(widgets_values[TEXT_WIDGET_INDEX], str)
    ):
        named_values["text"] = widgets_values[TEXT_WIDGET_INDEX]
    if (
        len(widgets_values) > LORA_LIST_WIDGET_INDEX
        and "loras" in named_values
        and isinstance(widgets_values[LORA_LIST_WIDGET_INDEX], list)
    ):
        named_values["loras"] = deepcopy(widgets_values[LORA_LIST_WIDGET_INDEX])


def update_model_path(
    node: Dict[str, Any],
    widget_index: int,
    resolved_model: Optional[ResolvedModel],
    metadata: CustomNodeMetadata,
) -> Optional[bool]:
    """Update one LoRA name in both the list and formatted text widgets."""
    adapter_id = metadata.adapter_id
    is_legacy_mapping = metadata.is_legacy_lora_manager
    if adapter_id != ADAPTER_ID and not is_legacy_mapping:
        return None

    original_name = metadata.original_identity
    if not original_name or widget_index != LORA_LIST_WIDGET_INDEX:
        return None

    widgets_values = node.get("widgets_values", [])
    lora_list = widgets_values[LORA_LIST_WIDGET_INDEX]
    if not isinstance(lora_list, list):
        log.warning(
            "Lora Manager list widget is not a list: "
            f"{type(lora_list)}"
        )
        return False

    new_name = _resolve_lora_name(resolved_model)
    if not new_name:
        return False

    original_stripped = str(original_name).strip()
    updated = False
    for lora_item in lora_list:
        if not isinstance(lora_item, dict):
            continue
        current_name = str(lora_item.get("name", "")).strip()
        if (
            current_name == original_stripped
            or current_name.lower() == original_stripped.lower()
        ):
            lora_item["name"] = new_name
            updated = True
            break

    if not updated:
        available = [
            item.get("name") for item in lora_list if isinstance(item, dict)
        ]
        log.warning(
            f"Lora '{original_name}' not found in Lora Manager list. "
            f"Available: {available}"
        )
        return False

    if (
        len(widgets_values) > TEXT_WIDGET_INDEX
        and isinstance(widgets_values[TEXT_WIDGET_INDEX], str)
    ):
        old_text = widgets_values[TEXT_WIDGET_INDEX]
        new_text = old_text.replace(
            f"<lora:{original_name}:", f"<lora:{new_name}:"
        )
        new_text = new_text.replace(
            f":{original_name}:", f":{new_name}:"
        )
        widgets_values[TEXT_WIDGET_INDEX] = new_text

    _sync_named_values(node)
    log.info(
        f"Updated Lora Manager model: {original_name} -> {new_name}"
    )
    return True


def append_model(
    node: Dict[str, Any],
    widget_index: int,
    resolved_model: Optional[ResolvedModel],
    metadata: CustomNodeMetadata,
    *,
    strength: float = 1.0,
    active: bool = True,
    allow_duplicates: bool = False,
) -> Optional[bool]:
    """Append a new LoRA entry without replacing existing list entries."""
    adapter_id = metadata.adapter_id
    is_legacy_mapping = metadata.is_legacy_lora_manager
    if (
        adapter_id != ADAPTER_ID
        and not is_legacy_mapping
        and node.get("type") not in NODE_TYPES
    ):
        return None

    if widget_index != LORA_LIST_WIDGET_INDEX:
        return False

    widgets_values = node.get("widgets_values")
    if (
        not isinstance(widgets_values, list)
        or len(widgets_values) <= LORA_LIST_WIDGET_INDEX
    ):
        return False

    lora_list = widgets_values[LORA_LIST_WIDGET_INDEX]
    if not isinstance(lora_list, list):
        log.warning(
            "Lora Manager list widget is not a list: "
            f"{type(lora_list)}"
        )
        return False

    new_name = _resolve_lora_name(resolved_model)
    if not new_name:
        return False

    if not allow_duplicates:
        new_name_lower = new_name.lower()
        for lora_item in lora_list:
            if not isinstance(lora_item, dict):
                continue
            current_name = str(lora_item.get("name", "")).strip()
            if current_name.lower() == new_name_lower:
                log.info(
                    f"Skipping append for duplicate Lora Manager entry: {new_name}"
                )
                return False

    lora_list.append(
        {
            "name": new_name,
            "strength": strength,
            "clipStrength": strength,
            "active": bool(active),
            "expanded": False,
            "locked": False,
        }
    )

    if (
        len(widgets_values) > TEXT_WIDGET_INDEX
        and isinstance(widgets_values[TEXT_WIDGET_INDEX], str)
    ):
        token = f"<lora:{new_name}:{strength:g}>"
        widgets_values[TEXT_WIDGET_INDEX] = (
            f"{widgets_values[TEXT_WIDGET_INDEX]} {token}".strip()
        )

    _sync_named_values(node)
    log.info(f"Appended Lora Manager model: {new_name}")
    return True


def should_skip_existing(reference: ModelReference) -> bool:
    """Existing list entries do not require matching or relinking."""
    return reference.exists is True


def adapt_loaded_model(
    reference: ModelReference,
    model_name: str,
    strength: Any,
) -> tuple[str, Any]:
    """Use the list entry's display name and strength."""
    return (
        reference.extra_value("name", model_name),
        reference.extra_value("strength", strength),
    )


ADAPTER = CustomNodeModelAdapter(
    adapter_id=ADAPTER_ID,
    node_types=NODE_TYPES,
    category_hint="loras",
    widget_categories={LORA_LIST_WIDGET_INDEX: "loras"},
    analyze_references=analyze_references,
    has_potential_reference=has_potential_reference,
    update_model_path=update_model_path,
    append_model=append_model,
    should_skip_existing=should_skip_existing,
    adapt_loaded_model=adapt_loaded_model,
    integration_info=CustomNodeIntegrationInfo(
        display_name="ComfyUI Lora Manager",
        package_name="ComfyUI-Lora-Manager",
        repo_url="https://github.com/willmiao/ComfyUI-Lora-Manager",
        summary=(
            "Supports Lora Loader V2, Lora Loader, and Lora Stacker nodes with <lora:...> tag sync."
        ),
        supports=(
            "Missing Models detection and workflow relinking",
            "Loaded Models (active, inactive, and live LoRA list/strength updates)",
            "Selection toolbox (M) popover and node context menu",
            "Metadata Transfer (Replace, Merge / Add, Replace + Add)",
            "Syncs LoRA names and <lora:name:strength> tags automatically",
        ),
        limitations=(
            "Disabled or zero-strength LoRA entries are marked inactive (hidden in Missing Models until 'Show inactive' is enabled).",
            "Lora Manager local archive metadata can also be used as a search source in Options.",
        ),
    ),
)
