"""Backend adapter metadata for rgthree Power Lora Loader."""

import os
import re
from copy import deepcopy
from typing import Any, Dict, Optional

from ..contracts import CustomNodeMetadata, ResolvedModel
from ..log_system import create_module_logger
from .base import CustomNodeIntegrationInfo, CustomNodeModelAdapter

log = create_module_logger(__name__)

ADAPTER_ID = "rgthree-power-lora-loader"
NODE_TYPES = ("Power Lora Loader (rgthree)",)
_LORA_NAMED_KEY_PATTERN = re.compile(r"lora_(\d+)")


def _resolve_target_path(resolved_model: Optional[ResolvedModel]) -> str:
    if not resolved_model:
        return ""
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


def _insert_named_slot(node: Dict[str, Any], item: Dict[str, Any]) -> None:
    named_values = node.get("widgets_values_named")
    if not isinstance(named_values, dict):
        return

    keys = list(named_values)
    lora_key_indexes = [
        index
        for index, key in enumerate(keys)
        if _LORA_NAMED_KEY_PATTERN.fullmatch(str(key))
    ]
    if lora_key_indexes:
        insert_index = lora_key_indexes[-1] + 1
        numbers = [
            int(match.group(1))
            for key in keys
            for match in [_LORA_NAMED_KEY_PATTERN.fullmatch(str(key))]
            if match
        ]
        next_number = max(numbers, default=0) + 1
    else:
        add_button_index = next(
            (index for index, key in enumerate(keys) if "Add Lora" in str(key)),
            len(keys),
        )
        insert_index = add_button_index
        next_number = 1

    entries = list(named_values.items())
    named_values.clear()
    named_values.update(
        [
            *entries[:insert_index],
            (f"lora_{next_number}", deepcopy(item)),
            *entries[insert_index:],
        ]
    )


def append_model(
    node: Dict[str, Any],
    _widget_index: int,
    resolved_model: Optional[ResolvedModel],
    _metadata: CustomNodeMetadata,
    *,
    strength: float = 1.0,
    active: bool = True,
) -> Optional[bool]:
    """Append a new LoRA slot without replacing existing slots."""
    new_path = _resolve_target_path(resolved_model)
    if not new_path:
        return False

    widgets_values = node.get("widgets_values")
    if not isinstance(widgets_values, list):
        return False

    template = next(
        (
            item
            for item in reversed(widgets_values)
            if isinstance(item, dict) and "lora" in item
        ),
        {"on": True, "lora": "", "strength": 1.0},
    )
    item = deepcopy(template)
    item["on"] = bool(active)
    item["lora"] = new_path
    item["strength"] = strength
    if "strengthTwo" in item and item["strengthTwo"] is not None:
        item["strengthTwo"] = strength

    last_lora_index = max(
        (
            index
            for index, value in enumerate(widgets_values)
            if isinstance(value, dict) and "lora" in value
        ),
        default=-1,
    )
    if last_lora_index >= 0:
        insert_index = last_lora_index + 1
    else:
        insert_index = len(widgets_values)
        if insert_index >= 2 and widgets_values[-1] == "" and widgets_values[-2] == {}:
            insert_index -= 2
        elif insert_index >= 1 and widgets_values[-1] == "":
            insert_index -= 1

    widgets_values.insert(insert_index, item)
    _insert_named_slot(node, item)
    log.info(f"Appended Power Lora Loader slot: {new_path}")
    return True


ADAPTER = CustomNodeModelAdapter(
    adapter_id=ADAPTER_ID,
    node_types=NODE_TYPES,
    category_hint="loras",
    append_model=append_model,
    integration_info=CustomNodeIntegrationInfo(
        display_name="rgthree Power Lora Loader",
        package_name="rgthree-comfy",
        repo_url="https://github.com/rgthree/rgthree-comfy",
        summary=(
            "Supports dynamic rgthree Power Lora stacks with live detection, relinking, and strength sync."
        ),
        supports=(
            "Missing Models detection and workflow relinking",
            "Loaded Models and live slot/strength updates",
            "Selection toolbox (M) popover and node context menu",
            "Metadata Transfer (Replace, Merge / Add, Replace + Add)",
        ),
        limitations=(
            "Disabled (off) or zero-strength LoRA slots are skipped during workflow analysis.",
        ),
    ),
)
