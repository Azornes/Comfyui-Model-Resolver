"""Transfer model selections from one workflow metadata source to another."""

import math
import os
import re
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from typing import Any, Dict, List, Optional

from .contracts import ModelReference, Resolution, ResolvedModel
from .custom_nodes import (
    append_custom_node_model,
    get_custom_node_model_adapter,
    get_custom_node_resolution_metadata,
)
from .custom_nodes.h3_lora_stack import _load_rows as _load_h3_lora_rows
from .custom_nodes.h3_lora_stack import _set_rows as _set_h3_lora_stack_rows
from .custom_nodes.lora_manager import NODE_TYPES as _LORA_MANAGER_NODE_TYPES
from .custom_nodes.lora_manager import (
    _sync_named_values as _sync_lora_manager_named_values,
)
from .path_utils import get_filename_from_path
from .type_utils import CATEGORY_MAP, normalize_category_token
from .workflow import dynamic_widgets
from .workflow.widgets import get_widget_name_candidates, normalize_widget_name
from .workflow_updater import update_model_path

_H3_LORA_STACK_NODE_TYPE = "H3VideoLoraStackForImage"
_APPEND_EMPTY_REASONS = {
    "lora-manager": "This LoRA Manager node has no appendable LoRA list",
    "rgthree-power-lora-loader": "This Power LoRA node has no appendable LoRA slots",
    "h3-lora-stack": "This H3 Image LoRA Stack node has no appendable LoRA list",
}
_LORA_MODEL_WIDGET_TYPES = {
    "LoraLoader",
    "LoraLoaderModelOnly",
    "LoraLoaderBypass",
    "LoraLoaderBypassModelOnly",
    "CreateHookLora",
    "CreateHookLoraModelOnly",
    "H3VideoLoraForImage",
}
_LORA_STRENGTH_NAMES = {
    "strength",
    "strength_model",
    "lora_strength",
    "lora_model_strength",
    "model_strength",
}
_TRANSFER_ACTIVITY_SCOPES = {"all", "active", "inactive"}


def normalize_transfer_category(value: Any) -> str:
    """Normalize the category names used by workflow and metadata payloads."""
    token = normalize_category_token(value)
    if not token or token in {"unknown", "none", "null"}:
        return ""
    return CATEGORY_MAP.get(token, token)


def _normalize_identity(value: Any) -> str:
    return str(value or "").strip().replace("\\", "/").casefold()


def _coerce_strength(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _coerce_active(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    return None


def normalize_transfer_activity_scope(value: Any) -> str:
    """Normalize the active/inactive imported LoRA filter used by transfers."""
    token = str(value or "all").strip().lower().replace("_", "-")
    if token in {"both", "active-inactive", "active-and-inactive"}:
        return "all"
    if token in _TRANSFER_ACTIVITY_SCOPES:
        return token
    raise ValueError("LoRA activity scope must be all, active, or inactive")


def _activity_matches_scope(active: Optional[bool], scope: str) -> bool:
    """Treat an unspecified LoRA state as active for backwards compatibility."""
    if scope == "all":
        return True
    if scope == "inactive":
        return active is False
    return active is not False


def _set_named_lora_strength(
    node: Mapping[str, Any],
    reference: ModelReference,
    strength: float,
) -> None:
    widget_index = reference.widget_index
    if not isinstance(widget_index, int):
        return
    named_values = node.get("widgets_values_named")
    if not isinstance(named_values, dict):
        return
    widget_name = reference.extra_value("widget_name")
    if not widget_name:
        keys = list(named_values)
        if widget_index < 0 or widget_index >= len(keys):
            return
        widget_name = keys[widget_index]
    named_value = named_values.get(widget_name)
    if reference.extra_value("nested_key") == "lora" and isinstance(named_value, dict):
        named_value["strength"] = strength


def _source_model(value: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(value, Mapping):
        return None

    path = ""
    for key in ("original_path", "resolved_path", "path", "name", "filename"):
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            path = candidate.strip()
            break
    category = normalize_transfer_category(value.get("category"))
    if not path or not category:
        return None
    if path.casefold().startswith("urn:") or value.get("is_urn"):
        return None

    normalized = {
        "path": path,
        "category": category,
        "strength": _coerce_strength(value.get("strength")),
        "active": _coerce_active(value.get("active")),
        "name": str(value.get("name") or get_filename_from_path(path)).strip(),
    }
    source_index = value.get("source_index")
    if isinstance(source_index, int) and not isinstance(source_index, bool) and source_index >= 0:
        normalized["source_index"] = source_index
    return normalized


def _scope_key(reference: ModelReference) -> tuple[str, bool, str]:
    return (
        str(reference.node_id),
        reference.is_top_level is not False,
        str(reference.subgraph_id or ""),
    )


def _selector_matches(reference: ModelReference, selector: Mapping[str, Any]) -> bool:
    if str(reference.node_id) != str(selector.get("node_id")):
        return False

    selector_is_top_level = selector.get("is_top_level") is not False
    if (reference.is_top_level is not False) != selector_is_top_level:
        return False
    if not selector_is_top_level and str(reference.subgraph_id or "") != str(
        selector.get("subgraph_id") or ""
    ):
        return False

    widget_index = selector.get("widget_index")
    if isinstance(widget_index, bool) or not isinstance(widget_index, int):
        return False
    if reference.widget_index != widget_index:
        return False

    selector_category = normalize_transfer_category(selector.get("category"))
    reference_category = normalize_transfer_category(reference.category)
    if selector_category and reference_category and selector_category != reference_category:
        return False

    selector_identity = ""
    for key in ("original_path", "name", "filename"):
        value = selector.get(key)
        if isinstance(value, str) and value.strip():
            selector_identity = _normalize_identity(value)
            break
    reference_identity = _normalize_identity(reference.original_path)
    return not (
        selector_identity
        and reference_identity
        and selector_identity != reference_identity
    )


def _find_workflow_node(workflow: Mapping[str, Any], reference: ModelReference) -> Optional[Dict[str, Any]]:
    node_id = str(reference.node_id)
    if reference.is_top_level is not False:
        nodes = workflow.get("nodes", [])
        if isinstance(nodes, list):
            return next(
                (
                    node
                    for node in nodes
                    if isinstance(node, dict) and str(node.get("id")) == node_id
                ),
                None,
            )
        return None

    definitions = workflow.get("definitions", {})
    subgraphs = definitions.get("subgraphs", []) if isinstance(definitions, dict) else []
    if not isinstance(subgraphs, list):
        return None
    for subgraph in subgraphs:
        if not isinstance(subgraph, dict) or str(subgraph.get("id")) != str(
            reference.subgraph_id or ""
        ):
            continue
        nodes = subgraph.get("nodes", [])
        if not isinstance(nodes, list):
            return None
        return next(
            (
                node
                for node in nodes
                if isinstance(node, dict) and str(node.get("id")) == node_id
            ),
            None,
        )
    return None


def _resolved_model(source: Mapping[str, Any]) -> ResolvedModel:
    path = str(source["path"])
    return ResolvedModel(
        path=path if os.path.isabs(path) else "",
        filename=get_filename_from_path(path),
        relative_path=path,
        category=str(source["category"]),
    )


def _build_resolution(reference: ModelReference, source: Mapping[str, Any]) -> Resolution:
    promoted_widget_name = reference.extra_value("promoted_widget_name") or reference.extra_value(
        "widget_name"
    )
    return Resolution(
        node_id=reference.node_id,
        widget_index=reference.widget_index,
        resolved_path=str(source["path"]),
        category=normalize_transfer_category(reference.category) or source["category"],
        resolved_model=_resolved_model(source),
        subgraph_id=reference.subgraph_id,
        is_top_level=reference.is_top_level is not False,
        nested_key=reference.extra_value("nested_key"),
        promoted_widget_name=promoted_widget_name,
        reference=reference,
        custom_node_metadata=get_custom_node_resolution_metadata(reference),
    )


def _resolution_payload(resolution: Resolution) -> Dict[str, Any]:
    payload = {
        "node_id": resolution.node_id,
        "widget_index": resolution.widget_index,
        "resolved_path": resolution.resolved_path,
        "category": resolution.category,
        "subgraph_id": resolution.subgraph_id,
        "is_top_level": resolution.is_top_level,
        "nested_key": resolution.nested_key,
        "promoted_widget_name": resolution.promoted_widget_name,
    }
    metadata = resolution.custom_node_metadata.to_dict()
    if metadata:
        payload["custom_node_metadata"] = metadata
    return payload


def _select_source_for_reference(
    category_sources: Sequence[Mapping[str, Any]],
    selector: Mapping[str, Any],
    position: int,
) -> Optional[Mapping[str, Any]]:
    """Resolve an optional explicit source index, then use positional mapping."""
    if not category_sources:
        return None

    selected_source_index = selector.get("source_index")
    if selected_source_index is not None:
        if (
            isinstance(selected_source_index, bool)
            or not isinstance(selected_source_index, int)
            or selected_source_index < 0
        ):
            raise ValueError("The selected metadata model index is invalid")
        source = next(
            (
                candidate
                for candidate in category_sources
                if candidate.get("source_index") == selected_source_index
            ),
            None,
        )
        if source is None:
            raise ValueError("The selected metadata model is no longer available")
        return source

    if len(category_sources) == 1:
        return category_sources[0]
    return category_sources[position] if position < len(category_sources) else None


def _update_h3_lora_stack_row_field(
    node: Dict[str, Any],
    reference: ModelReference,
    field_name: str,
    field_value: Any,
    fallback_identity: Optional[str] = None,
) -> bool:
    widgets_values = node.get("widgets_values", [])
    if not isinstance(widgets_values, list) or not widgets_values:
        return False
    rows, stored_as_string = _load_h3_lora_rows(widgets_values[0])
    if rows is None:
        return False
    target_identities = {
        identity
        for identity in (
            _normalize_identity(reference.original_path),
            _normalize_identity(fallback_identity),
        )
        if identity
    }
    for row in rows:
        if not isinstance(row, dict):
            continue
        if _normalize_identity(row.get("name")) in target_identities:
            row[field_name] = field_value
            _set_h3_lora_stack_rows(node, rows, stored_as_string)
            return True
    return False


def _set_lora_strength(
    node: Dict[str, Any],
    reference: ModelReference,
    strength: Optional[float],
    *,
    fallback_identity: Optional[str] = None,
) -> bool:
    """Copy a source LoRA strength where the target node exposes one."""
    if strength is None or normalize_transfer_category(reference.category) != "loras":
        return False
    widgets_values = node.get("widgets_values", [])
    if not isinstance(widgets_values, list):
        return False
    widget_index = reference.widget_index
    if not isinstance(widget_index, int) or widget_index < 0 or widget_index >= len(widgets_values):
        return False

    value = widgets_values[widget_index]
    nested_key = reference.extra_value("nested_key")
    if nested_key == "lora" and isinstance(value, dict):
        value["strength"] = strength
        _set_named_lora_strength(node, reference, strength)
        return True

    adapter_id = reference.extra_value("custom_node_adapter")
    if adapter_id == "h3-lora-stack" or node.get("type") == _H3_LORA_STACK_NODE_TYPE:
        return _update_h3_lora_stack_row_field(
            node,
            reference,
            "strength",
            strength,
            fallback_identity=fallback_identity,
        )

    if adapter_id == "lora-manager" or node.get("type") in _LORA_MANAGER_NODE_TYPES:
        if len(widgets_values) <= 2 or not isinstance(widgets_values[2], list):
            return False
        target_identities = {
            identity
            for identity in (
                _normalize_identity(reference.original_path),
                _normalize_identity(fallback_identity),
            )
            if identity
        }
        for item in widgets_values[2]:
            if not isinstance(item, dict):
                continue
            if _normalize_identity(item.get("name")) in target_identities:
                item["strength"] = strength
                if len(widgets_values) > 1 and isinstance(widgets_values[1], str):
                    item_name = str(item.get("name") or "").strip()
                    if item_name:
                        widgets_values[1] = re.sub(
                            rf"(<lora:{re.escape(item_name)}:)[^>]+>",
                            rf"\g<1>{strength:g}>",
                            widgets_values[1],
                            count=1,
                            flags=re.IGNORECASE,
                        )
                return True
        return False

    widget_names_by_index: Dict[int, set[str]] = {}
    for index in range(len(widgets_values)):
        names = {
            normalize_widget_name(name)
            for name in [
                *get_widget_name_candidates(node, index),
                dynamic_widgets.get_dynamic_serialized_widget_name(node, index),
            ]
            if name
        }
        widget_names_by_index[index] = names

    target_names = widget_names_by_index.get(widget_index, set())
    strength_indexes: List[int] = []
    indexed_match = next(
        (
            match
            for name in target_names
            for match in [re.fullmatch(r"lora_(\d+)_name", name)]
            if match
        ),
        None,
    )
    if indexed_match:
        number = indexed_match.group(1)
        for index, names in widget_names_by_index.items():
            if names.intersection(
                {
                    f"lora_{number}_model_strength",
                    f"lora_{number}_strength",
                }
            ):
                strength_indexes.append(index)

    if not strength_indexes:
        for index, names in widget_names_by_index.items():
            if names.intersection(_LORA_STRENGTH_NAMES):
                strength_indexes.append(index)

    if not strength_indexes and node.get("type") in _LORA_MODEL_WIDGET_TYPES:
        candidate_index = widget_index + 1
        if candidate_index < len(widgets_values):
            strength_indexes.append(candidate_index)

    for index in strength_indexes:
        if index == widget_index:
            continue
        widgets_values[index] = strength
        return True
    return False


def _set_lora_active(
    node: Dict[str, Any],
    reference: ModelReference,
    active: Optional[bool],
    *,
    fallback_identity: Optional[str] = None,
) -> bool:
    """Copy a source LoRA's enabled state when the target serializes one."""
    if active is None or normalize_transfer_category(reference.category) != "loras":
        return False
    widgets_values = node.get("widgets_values", [])
    if not isinstance(widgets_values, list):
        return False

    widget_index = reference.widget_index
    if not isinstance(widget_index, int) or widget_index < 0 or widget_index >= len(widgets_values):
        return False
    value = widgets_values[widget_index]
    nested_key = reference.extra_value("nested_key")
    adapter_id = reference.extra_value("custom_node_adapter")

    if nested_key == "lora" and isinstance(value, dict):
        if "on" not in value and adapter_id != "rgthree-power-lora-loader":
            return False
        value["on"] = active
        named_values = node.get("widgets_values_named")
        if isinstance(named_values, dict):
            widget_name = reference.extra_value("widget_name")
            if not widget_name:
                keys = list(named_values)
                if 0 <= widget_index < len(keys):
                    widget_name = keys[widget_index]
            named_value = named_values.get(widget_name) if widget_name else None
            if isinstance(named_value, dict):
                named_value["on"] = active
        return True

    if adapter_id == "h3-lora-stack" or node.get("type") == _H3_LORA_STACK_NODE_TYPE:
        return _update_h3_lora_stack_row_field(
            node,
            reference,
            "enabled",
            active,
            fallback_identity=fallback_identity,
        )

    if adapter_id != "lora-manager" and node.get("type") not in _LORA_MANAGER_NODE_TYPES:
        return False
    if len(widgets_values) <= 2 or not isinstance(widgets_values[2], list):
        return False
    target_identities = {
        identity
        for identity in (
            _normalize_identity(reference.original_path),
            _normalize_identity(fallback_identity),
        )
        if identity
    }
    for item in widgets_values[2]:
        if not isinstance(item, dict):
            continue
        if _normalize_identity(item.get("name")) in target_identities:
            item["active"] = active
            return True
    return False


def _lora_name(source: Mapping[str, Any]) -> str:
    filename = get_filename_from_path(str(source["path"]))
    stem, _extension = os.path.splitext(filename)
    return stem or filename


def _append_lora_sources(
    node: Dict[str, Any],
    reference: ModelReference,
    sources: Sequence[Mapping[str, Any]],
) -> int:
    """Append source LoRAs through the target node's custom-node adapter."""
    adapter = get_custom_node_model_adapter(node)
    if adapter is None or not adapter.append_model:
        return 0
    metadata = get_custom_node_resolution_metadata(reference)
    widget_index = reference.widget_index if isinstance(reference.widget_index, int) else 0
    appended = 0
    for source in sources:
        source_strength = source.get("strength")
        source_active = source.get("active")
        options: Dict[str, Any] = {
            "strength": source_strength if source_strength is not None else 1.0,
            "active": source_active if source_active is not None else True,
        }
        if adapter.adapter_id == "lora-manager":
            options["allow_duplicates"] = True
        if append_custom_node_model(
            node,
            widget_index,
            _resolved_model(source),
            metadata,
            **options,
        ):
            appended += 1
    return appended


def _get_appendable_lora_adapter(node: Dict[str, Any]):
    adapter = get_custom_node_model_adapter(node)
    if adapter and adapter.append_model and adapter.category_hint == "loras":
        return adapter
    return None


def _append_empty_reason(adapter_id: str) -> str:
    return _APPEND_EMPTY_REASONS.get(
        adapter_id,
        "This node has no appendable LoRA list",
    )


def transfer_models_to_workflow(
    workflow: Dict[str, Any],
    source_models: Sequence[Any],
    target_refs: Sequence[Any],
    *,
    mode: str = "replace",
    activity_scope: str = "all",
    inventory: Any = None,
) -> Dict[str, Any]:
    """Apply selected metadata models to selected workflow model slots.

    ``replace`` changes only checked target slots. ``merge``/``add`` keeps the
    current values and appends to the two supported multi-LoRA list formats.
    ``replace-add`` replaces selected LoRA slots and appends any remaining
    imported LoRAs to supported multi-LoRA list formats.
    """
    if not isinstance(workflow, dict):
        raise ValueError("Workflow JSON must be an object")
    normalized_mode = str(mode or "replace").strip().lower().replace("_", "-")
    if normalized_mode in {"merge", "add", "merge-add"}:
        normalized_mode = "merge"
    elif normalized_mode in {"replace-add", "replaceadd", "replace-plus-add"}:
        normalized_mode = "replace-add"
    elif normalized_mode != "replace":
        raise ValueError("Transfer mode must be replace, replace-add, or merge")
    normalized_activity_scope = normalize_transfer_activity_scope(activity_scope)
    if not isinstance(source_models, Sequence) or isinstance(source_models, (str, bytes)):
        raise ValueError("source_models must be an array")
    if not isinstance(target_refs, Sequence) or isinstance(target_refs, (str, bytes)):
        raise ValueError("target_refs must be an array")

    sources = [normalized for item in source_models if (normalized := _source_model(item))]
    if not sources:
        raise ValueError("No transferable metadata models were selected")
    if not target_refs:
        raise ValueError("No workflow model slots were selected")

    if inventory is None:
        from .workflow.inventory import get_workflow_model_inventory

        inventory = get_workflow_model_inventory(workflow)
    available_refs = [
        item if isinstance(item, ModelReference) else ModelReference.from_mapping(item)
        for item in (getattr(inventory, "model_refs", ()) or ())
    ]

    selected_refs: List[ModelReference] = []
    selected_ref_selectors: List[tuple[ModelReference, Mapping[str, Any]]] = []
    used_ref_indexes = set()
    skipped: List[Dict[str, Any]] = []
    for selector in target_refs:
        if not isinstance(selector, Mapping):
            skipped.append({"reason": "Invalid target model slot"})
            continue
        match_index = next(
            (
                index
                for index, reference in enumerate(available_refs)
                if index not in used_ref_indexes and _selector_matches(reference, selector)
            ),
            None,
        )
        if match_index is None:
            skipped.append({
                "node_id": selector.get("node_id"),
                "widget_index": selector.get("widget_index"),
                "reason": "The selected workflow model slot is no longer available",
            })
            continue
        used_ref_indexes.add(match_index)
        reference = available_refs[match_index]
        selected_refs.append(reference)
        selected_ref_selectors.append((reference, selector))

    if not selected_refs:
        raise ValueError("The selected workflow model slots are no longer available")

    refs_by_scope: OrderedDict[tuple[str, bool, str], List[ModelReference]] = OrderedDict()
    for reference in selected_refs:
        refs_by_scope.setdefault(_scope_key(reference), []).append(reference)
    sources_by_category: OrderedDict[str, List[Dict[str, Any]]] = OrderedDict()
    for source in sources:
        sources_by_category.setdefault(source["category"], []).append(source)
    transfer_sources_by_category: OrderedDict[str, List[Dict[str, Any]]] = OrderedDict()
    for category, category_sources in sources_by_category.items():
        transfer_sources_by_category[category] = [
            source
            for source in category_sources
            if category != "loras"
            or _activity_matches_scope(source.get("active"), normalized_activity_scope)
        ]

    # Build assignments in selection order across the complete workflow. One
    # source intentionally fans out to every compatible target; multiple
    # sources map one-to-one until either side is exhausted.
    source_by_reference: Dict[int, Mapping[str, Any]] = {}
    selected_refs_by_category: OrderedDict[
        str, List[tuple[ModelReference, Mapping[str, Any]]]
    ] = OrderedDict()
    for reference, selector in selected_ref_selectors:
        category = normalize_transfer_category(reference.category)
        if category:
            selected_refs_by_category.setdefault(category, []).append((reference, selector))
    for category, category_refs in selected_refs_by_category.items():
        category_sources = transfer_sources_by_category.get(category, [])
        for source_position, (reference, selector) in enumerate(category_refs):
            source = _select_source_for_reference(
                category_sources,
                selector,
                source_position,
            )
            if source is not None:
                source_by_reference[id(reference)] = source

    selector_by_reference = {
        id(reference): selector
        for reference, selector in selected_ref_selectors
    }

    resolutions: List[Dict[str, Any]] = []
    updates: List[Dict[str, Any]] = []
    requires_full_reload = normalized_mode == "merge"
    strength_changed = False
    active_state_changed = False

    for _scope, scope_refs in refs_by_scope.items():
        node = _find_workflow_node(workflow, scope_refs[0])
        if not node:
            skipped.append({"node_id": scope_refs[0].node_id, "reason": "Workflow node not found"})
            continue
        node_type = str(node.get("type") or "")
        refs_by_category: OrderedDict[str, List[ModelReference]] = OrderedDict()
        for reference in scope_refs:
            category = normalize_transfer_category(reference.category)
            if category:
                refs_by_category.setdefault(category, []).append(reference)

        appendable_lora_adapter = _get_appendable_lora_adapter(node)
        if normalized_mode == "merge":
            if appendable_lora_adapter is not None:
                lora_sources = transfer_sources_by_category.get("loras", [])
                appended = _append_lora_sources(node, scope_refs[0], lora_sources)
                if appended:
                    updates.append({
                        "node_id": scope_refs[0].node_id,
                        "node_type": node_type,
                        "category": "loras",
                        "operation": "merge",
                        "count": appended,
                    })
                elif lora_sources:
                    skipped.append({
                        "node_id": scope_refs[0].node_id,
                        "reason": _append_empty_reason(appendable_lora_adapter.adapter_id),
                    })
                continue

            matching_source_categories = [
                category
                for category in refs_by_category
                if transfer_sources_by_category.get(category)
            ]
            if matching_source_categories:
                skipped.append({
                    "node_id": scope_refs[0].node_id,
                    "node_type": node_type,
                    "reason": "Merge/Add is available for multi-model LoRA nodes only; the current values were kept",
                })
            continue

        if normalized_mode == "replace-add" and appendable_lora_adapter is not None:
            lora_references = refs_by_category.get("loras", [])
            lora_sources = transfer_sources_by_category.get("loras", [])
            used_source_ids = set()

            for source_position, reference in enumerate(lora_references):
                selector = selector_by_reference.get(id(reference), {})
                source = _select_source_for_reference(
                    lora_sources,
                    selector,
                    source_position,
                )
                if source is None:
                    continue
                resolution = _build_resolution(reference, source)
                if not update_model_path(workflow, resolution):
                    skipped.append({
                        "node_id": reference.node_id,
                        "widget_index": reference.widget_index,
                        "reason": "The selected workflow model slot could not be updated",
                    })
                    continue
                used_source_ids.add(id(source))
                fallback_id = (
                    str(source["path"])
                    if node_type == _H3_LORA_STACK_NODE_TYPE
                    else _lora_name(source)
                )
                if _set_lora_strength(
                    node,
                    reference,
                    source.get("strength"),
                    fallback_identity=fallback_id,
                ):
                    strength_changed = True
                if _set_lora_active(
                    node,
                    reference,
                    source.get("active"),
                    fallback_identity=fallback_id,
                ):
                    active_state_changed = True
                if node_type in _LORA_MANAGER_NODE_TYPES:
                    _sync_lora_manager_named_values(node)
                resolutions.append(_resolution_payload(resolution))
                updates.append({
                    "node_id": reference.node_id,
                    "widget_index": reference.widget_index,
                    "node_type": reference.node_type,
                    "category": "loras",
                    "operation": "replace",
                    "source": source["path"],
                })
                if reference.is_top_level is False or node_type == _H3_LORA_STACK_NODE_TYPE:
                    requires_full_reload = True

            append_sources = [
                source for source in lora_sources if id(source) not in used_source_ids
            ]
            appended = _append_lora_sources(node, scope_refs[0], append_sources)
            if appended:
                requires_full_reload = True
                updates.append({
                    "node_id": scope_refs[0].node_id,
                    "node_type": node_type,
                    "category": "loras",
                    "operation": "replace-add",
                    "count": appended,
                })
            elif append_sources:
                skipped.append({
                    "node_id": scope_refs[0].node_id,
                    "reason": _append_empty_reason(appendable_lora_adapter.adapter_id),
                })
            continue

        for category, references in refs_by_category.items():
            if not transfer_sources_by_category.get(category):
                continue
            for reference in references:
                source = source_by_reference.get(id(reference))
                if source is None:
                    continue
                resolution = _build_resolution(reference, source)
                if not update_model_path(workflow, resolution):
                    skipped.append({
                        "node_id": reference.node_id,
                        "widget_index": reference.widget_index,
                        "reason": "The selected workflow model slot could not be updated",
                    })
                    continue
                fallback_id = (
                    str(source["path"])
                    if node_type == _H3_LORA_STACK_NODE_TYPE
                    else _lora_name(source)
                )
                if _set_lora_strength(
                    node,
                    reference,
                    source.get("strength"),
                    fallback_identity=fallback_id,
                ):
                    strength_changed = True
                if _set_lora_active(
                    node,
                    reference,
                    source.get("active"),
                    fallback_identity=fallback_id,
                ):
                    active_state_changed = True
                if node_type in _LORA_MANAGER_NODE_TYPES:
                    _sync_lora_manager_named_values(node)
                resolutions.append(_resolution_payload(resolution))
                updates.append({
                    "node_id": reference.node_id,
                    "widget_index": reference.widget_index,
                    "node_type": reference.node_type,
                    "category": category,
                    "operation": "replace",
                    "source": source["path"],
                })
                if reference.is_top_level is False or node_type == _H3_LORA_STACK_NODE_TYPE:
                    requires_full_reload = True

    if strength_changed or active_state_changed:
        requires_full_reload = True

    updated_count = sum(
        int(item.get("count", 0))
        if item.get("operation") in {"merge", "replace-add"}
        else 1
        for item in updates
    )
    if not updated_count:
        raise ValueError("No selected workflow model slot could accept the metadata model")

    return {
        "success": True,
        "workflow": workflow,
        "mode": normalized_mode,
        "updated": updated_count,
        "updates": updates,
        "skipped": skipped,
        "requires_full_reload": requires_full_reload,
        "resolutions": [] if requires_full_reload else resolutions,
    }


__all__ = ["normalize_transfer_category", "transfer_models_to_workflow"]
