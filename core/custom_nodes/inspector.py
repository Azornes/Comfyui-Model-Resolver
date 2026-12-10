"""Runtime inspection helpers for reporting and integrating custom nodes."""

from __future__ import annotations

import ast
import inspect
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

from ..log_system import create_module_logger
from ..path_utils import is_path_within
from .ast_scanner import (
    _extract_widget_schema_from_input_types_ast,
    get_custom_nodes_search_directories,
)
from .registry import get_custom_node_model_adapter

log = create_module_logger(__name__)

_REPO_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_GIT_SSH_RE = re.compile(r"^git@([^:]+):(.+?)(?:\.git)?/?$")
_JS_EXTENSIONS = (".js", ".mjs", ".ts")
_MAX_JS_FILES = 25
_MAX_COMBO_SAMPLE = 5
_MAX_URL_FIELD_CHARS = 2200


def _sanitize_repo_url(raw_url: str) -> str:
    text = str(raw_url or "").strip()
    if not text:
        return ""
    ssh_match = _GIT_SSH_RE.match(text)
    if ssh_match:
        host, path = ssh_match.groups()
        return f"https://{host}/{path.lstrip('/')}"
    try:
        parsed = urlparse(text)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    # Strip embedded credentials from git remote URLs.
    hostname = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    clean_netloc = f"{hostname}{port}"
    clean_path = re.sub(r"\.git/?$", "", parsed.path or "")
    return urlunparse((parsed.scheme.lower(), clean_netloc, clean_path, "", "", ""))


def _extract_repo_url_from_package(package_dir: str) -> str:
    if not package_dir or not os.path.isdir(package_dir):
        return ""

    git_config = os.path.join(package_dir, ".git", "config")
    if os.path.isfile(git_config):
        try:
            with open(git_config, encoding="utf-8", errors="replace") as handle:
                in_origin = False
                for line in handle:
                    stripped = line.strip()
                    if stripped.startswith("["):
                        in_origin = stripped.lower() == '[remote "origin"]'
                        continue
                    if in_origin and stripped.lower().startswith("url"):
                        _, _, value = stripped.partition("=")
                        cleaned = _sanitize_repo_url(value)
                        if cleaned:
                            return cleaned
        except OSError:
            pass

    pyproject_path = os.path.join(package_dir, "pyproject.toml")
    if os.path.isfile(pyproject_path):
        try:
            with open(pyproject_path, encoding="utf-8", errors="replace") as handle:
                content = handle.read(64_000)
            for line in content.splitlines():
                lowered = line.strip().lower()
                if any(
                    lowered.startswith(key)
                    for key in ("repository", "homepage", "source", "url")
                ):
                    match = _REPO_URL_RE.search(line)
                    if match:
                        cleaned = _sanitize_repo_url(match.group(0))
                        if cleaned:
                            return cleaned
        except OSError:
            pass

    return ""


def _resolve_package_location(
    cls: Any,
    custom_nodes_dirs: Optional[List[str]] = None,
) -> Tuple[str, str, str]:
    """Return (package_name, package_dir, relative_source_file)."""
    try:
        source_file = inspect.getsourcefile(cls) or inspect.getfile(cls)
    except (TypeError, OSError):
        source_file = None

    if not source_file:
        module_name = str(getattr(cls, "__module__", "") or "")
        return module_name, "", ""

    abs_source = os.path.abspath(source_file)
    search_dirs = (
        custom_nodes_dirs
        if custom_nodes_dirs is not None
        else get_custom_nodes_search_directories()
    )
    for cn_dir in search_dirs:
        abs_cn_dir = os.path.abspath(cn_dir)
        if not is_path_within(abs_source, abs_cn_dir):
            continue
        rel_to_cn = os.path.relpath(abs_source, abs_cn_dir)
        parts = rel_to_cn.split(os.sep)
        if not parts:
            continue
        package_name = parts[0]
        package_dir = os.path.join(abs_cn_dir, package_name)
        rel_source = os.path.relpath(abs_source, package_dir).replace("\\", "/")
        return package_name, package_dir, rel_source

    return str(getattr(cls, "__module__", "") or "ComfyUI core"), "", os.path.basename(abs_source)


def _get_comfy_node_registries() -> Tuple[Dict[str, Any], Dict[str, str]]:
    try:
        import nodes

        mappings = getattr(nodes, "NODE_CLASS_MAPPINGS", None)
        display_names = getattr(nodes, "NODE_DISPLAY_NAME_MAPPINGS", None)
        return (
            mappings if isinstance(mappings, dict) else {},
            display_names if isinstance(display_names, dict) else {},
        )
    except Exception:
        return {}, {}


def _get_node_integration_status(node_type: str) -> Dict[str, Any]:
    from ..workflow.widgets import NODE_TYPE_MODEL_WIDGET_CATEGORIES

    adapter = get_custom_node_model_adapter(node_type)
    if adapter is not None:
        return {
            "level": "adapter",
            "adapter_id": adapter.adapter_id,
            "widget_categories": dict(adapter.widget_categories),
        }
    if node_type in NODE_TYPE_MODEL_WIDGET_CATEGORIES:
        return {
            "level": "static_rule",
            "adapter_id": None,
            "widget_categories": dict(NODE_TYPE_MODEL_WIDGET_CATEGORIES[node_type]),
        }
    return {
        "level": "generic_or_unintegrated",
        "adapter_id": None,
        "widget_categories": {},
    }


def list_installed_custom_nodes(
    *,
    custom_nodes_dirs: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Return installed ComfyUI node types with package and integration metadata."""
    class_mappings, display_mappings = _get_comfy_node_registries()
    search_dirs = (
        custom_nodes_dirs
        if custom_nodes_dirs is not None
        else get_custom_nodes_search_directories()
    )
    items: List[Dict[str, Any]] = []
    for node_type, cls in class_mappings.items():
        node_type_str = str(node_type or "").strip()
        if not node_type_str:
            continue
        package_name, package_dir, _ = _resolve_package_location(
            cls, custom_nodes_dirs=search_dirs
        )
        is_custom_node = bool(package_dir)
        display_name = str(
            display_mappings.get(node_type_str)
            or getattr(cls, "TITLE", "")
            or node_type_str
        ).strip()
        category = str(getattr(cls, "CATEGORY", "") or "").strip()
        status = _get_node_integration_status(node_type_str)
        items.append(
            {
                "node_type": node_type_str,
                "display_name": display_name,
                "category": category,
                "package_name": package_name,
                "is_custom_node": is_custom_node,
                "integration_level": status["level"],
                "adapter_id": status["adapter_id"],
            }
        )

    items.sort(
        key=lambda item: (
            not item["is_custom_node"],
            str(item["package_name"]).lower(),
            str(item["display_name"]).lower(),
            str(item["node_type"]).lower(),
        )
    )
    return items


def _summarize_input_spec(spec: Any) -> Any:
    if isinstance(spec, (list, tuple)) and spec:
        first = spec[0]
        rest = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
        if isinstance(first, (list, tuple, set)):
            values = [str(v) for v in first]
            summary: Dict[str, Any] = {
                "type": "COMBO",
                "options_count": len(values),
                "sample_options": values[:_MAX_COMBO_SAMPLE],
            }
            if rest:
                summary["options"] = rest
            return summary
        return [first, rest] if rest else [first]
    return spec


def _extract_runtime_schema(cls: Any) -> Dict[str, Any]:
    if cls is None:
        return {"api_style": "unknown"}

    define_schema = getattr(cls, "define_schema", None)
    if callable(define_schema):
        try:
            schema = define_schema()
            inputs_list = []
            for inp in getattr(schema, "inputs", []) or []:
                entry: Dict[str, Any] = {
                    "name": getattr(inp, "id", None) or getattr(inp, "name", None) or str(inp),
                    "type": type(inp).__name__,
                }
                options = getattr(inp, "options", None)
                if isinstance(options, (list, tuple, set)):
                    opts = [str(v) for v in options]
                    entry["options_count"] = len(opts)
                    entry["sample_options"] = opts[:_MAX_COMBO_SAMPLE]
                for attr in ("default", "multiline", "min", "max", "step"):
                    val = getattr(inp, attr, None)
                    if val is not None:
                        entry[attr] = val
                inputs_list.append(entry)
            outputs_list = [
                getattr(out, "id", None)
                or getattr(out, "display_name", None)
                or type(out).__name__
                for out in (getattr(schema, "outputs", []) or [])
            ]
            return {
                "api_style": "v3_define_schema",
                "node_id": getattr(schema, "node_id", None),
                "display_name": getattr(schema, "display_name", None),
                "category": getattr(schema, "category", None),
                "inputs": inputs_list,
                "outputs": outputs_list,
            }
        except Exception as exc:
            log.debug(f"Could not inspect V3 define_schema for {cls}: {exc}")

    input_types_fn = getattr(cls, "INPUT_TYPES", None)
    if callable(input_types_fn):
        try:
            raw_inputs = input_types_fn()
            summarized: Dict[str, Any] = {}
            if isinstance(raw_inputs, dict):
                for section in ("required", "optional", "hidden"):
                    section_dict = raw_inputs.get(section)
                    if isinstance(section_dict, dict):
                        summarized[section] = {
                            str(k): _summarize_input_spec(v)
                            for k, v in section_dict.items()
                        }
            return {
                "api_style": "v1_input_types",
                "category": getattr(cls, "CATEGORY", None),
                "inputs": summarized,
                "return_types": list(getattr(cls, "RETURN_TYPES", ()) or ()),
                "return_names": list(getattr(cls, "RETURN_NAMES", ()) or ()),
            }
        except Exception as exc:
            log.debug(f"Could not inspect INPUT_TYPES for {cls}: {exc}")

    return {"api_style": "unknown"}


def _inspect_package_js_files(
    package_dir: str, cls: Any
) -> Tuple[List[str], Dict[str, bool]]:
    indicators = {
        "uses_dom_widget": False,
        "uses_on_configure": False,
        "uses_set_dirty_canvas": False,
        "uses_widget_callback": False,
    }
    if not package_dir or not os.path.isdir(package_dir):
        return [], indicators

    web_rel = "web"
    try:
        module_name = getattr(cls, "__module__", "")
        if module_name:
            import sys

            mod = sys.modules.get(module_name)
            mod_web_dir = getattr(mod, "WEB_DIRECTORY", None)
            if isinstance(mod_web_dir, str) and mod_web_dir.strip():
                web_rel = mod_web_dir.strip().lstrip("./\\")
    except Exception:
        pass

    candidate_dirs = []
    for rel in dict.fromkeys([web_rel, "web", "js"]):
        full = os.path.abspath(os.path.join(package_dir, rel))
        if is_path_within(full, package_dir) and os.path.isdir(full):
            candidate_dirs.append(full)

    js_files: List[str] = []
    for root_dir in candidate_dirs:
        for walk_root, dirs, files in os.walk(root_dir, followlinks=False):
            dirs[:] = [d for d in dirs if d not in {"node_modules", ".git"}]
            for fname in sorted(files):
                if not fname.lower().endswith(_JS_EXTENSIONS):
                    continue
                full_path = os.path.join(walk_root, fname)
                rel_path = os.path.relpath(full_path, package_dir).replace("\\", "/")
                if rel_path not in js_files:
                    js_files.append(rel_path)
                try:
                    if os.path.getsize(full_path) <= 300_000:
                        with open(full_path, encoding="utf-8", errors="replace") as handle:
                            text = handle.read()
                        if "addDOMWidget" in text:
                            indicators["uses_dom_widget"] = True
                        if "onConfigure" in text:
                            indicators["uses_on_configure"] = True
                        if "setDirtyCanvas" in text:
                            indicators["uses_set_dirty_canvas"] = True
                        if ".callback" in text:
                            indicators["uses_widget_callback"] = True
                except OSError:
                    pass
                if len(js_files) >= _MAX_JS_FILES:
                    return js_files, indicators

    return js_files, indicators


def _inspect_single_file_ast(
    package_dir: str, rel_source: str, cls: Any
) -> List[Dict[str, Any]]:
    if not package_dir or not rel_source or cls is None:
        return []
    full_path = os.path.abspath(os.path.join(package_dir, rel_source))
    if not is_path_within(full_path, package_dir) or not os.path.isfile(full_path):
        return []
    try:
        if os.path.getsize(full_path) > 500_000:
            return []
        with open(full_path, encoding="utf-8", errors="replace") as handle:
            tree = ast.parse(handle.read(), filename=full_path)
    except Exception:
        return []

    class_name = getattr(cls, "__name__", "")
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == "INPUT_TYPES":
                    return _extract_widget_schema_from_input_types_ast(child)
    return []


def _sanitize_sample_node(sample_node: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(sample_node, dict):
        return None
    kept_keys = (
        "id",
        "type",
        "title",
        "mode",
        "inputs",
        "outputs",
        "widgets_values",
        "widgets_values_named",
        "properties",
    )
    cleaned: Dict[str, Any] = {}
    for key in kept_keys:
        if key in sample_node and sample_node[key] is not None:
            cleaned[key] = sample_node[key]
    return cleaned or None


def _truncate_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 60].rstrip() + "\n... (truncated for URL; paste full copied report)"


def inspect_custom_node(
    node_type: str,
    sample_node: Optional[Dict[str, Any]] = None,
    *,
    custom_nodes_dirs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Collect schema, repo URL, JS files, AST status, and agent/issue reports for a node."""
    normalized_type = str(node_type or "").strip()
    if not normalized_type:
        raise ValueError("node_type is required")

    class_mappings, display_mappings = _get_comfy_node_registries()
    cls = class_mappings.get(normalized_type)
    search_dirs = (
        custom_nodes_dirs
        if custom_nodes_dirs is not None
        else get_custom_nodes_search_directories()
    )

    package_name, package_dir, rel_source = (
        _resolve_package_location(cls, custom_nodes_dirs=search_dirs)
        if cls is not None
        else ("unknown", "", "")
    )
    repo_url = _extract_repo_url_from_package(package_dir)
    schema = _extract_runtime_schema(cls)
    display_name = str(
        display_mappings.get(normalized_type)
        or schema.get("display_name")
        or getattr(cls, "TITLE", "")
        or (sample_node.get("title") if isinstance(sample_node, dict) else "")
        or normalized_type
    ).strip()
    category = str(
        schema.get("category")
        or (getattr(cls, "CATEGORY", "") if cls is not None else "")
        or ""
    ).strip()
    js_files, js_indicators = _inspect_package_js_files(package_dir, cls)
    ast_hints = _inspect_single_file_ast(package_dir, rel_source, cls)
    status = _get_node_integration_status(normalized_type)
    clean_sample = _sanitize_sample_node(sample_node)

    details_payload = {
        "node_type": normalized_type,
        "display_name": display_name,
        "category": category,
        "package_name": package_name,
        "repo_url": repo_url,
        "python_source_file": rel_source,
        "api_style": schema.get("api_style", "unknown"),
        "integration_status": status,
        "ast_scanner_hints": ast_hints,
        "js_files": js_files,
        "js_indicators": js_indicators,
        "schema": schema,
    }
    details_json = json.dumps(details_payload, indent=2, ensure_ascii=False)
    sample_json = (
        json.dumps(clean_sample, indent=2, ensure_ascii=False)
        if clean_sample is not None
        else ""
    )

    agent_prompt_lines = [
        f"Please add Model Resolver support for ComfyUI custom node `{normalized_type}` (`{display_name}`).",
        "Follow the `integrate-custom-node` skill checklist in `.agents/skills/integrate-custom-node/SKILL.md`.",
        "",
        f"- **Node type:** `{normalized_type}`",
        f"- **Display name:** {display_name}",
        f"- **Package:** `{package_name}`",
    ]
    if repo_url:
        agent_prompt_lines.append(f"- **Repository:** {repo_url}")
    if rel_source:
        agent_prompt_lines.append(f"- **Python source:** `{rel_source}`")
    agent_prompt_lines.extend(
        [
            f"- **API style:** `{schema.get('api_style', 'unknown')}`",
            f"- **Current support:** `{status['level']}`",
            "",
            "### Detected Schema & Frontend Details",
            "```json",
            details_json,
            "```",
        ]
    )
    if sample_json:
        agent_prompt_lines.extend(
            [
                "",
                "### Sample Workflow Node JSON",
                "```json",
                sample_json,
                "```",
            ]
        )

    issue_details = _truncate_text(
        f"```json\n{details_json}\n```", _MAX_URL_FIELD_CHARS
    )
    issue_sample = (
        _truncate_text(f"```json\n{sample_json}\n```", _MAX_URL_FIELD_CHARS)
        if sample_json
        else "No workflow sample provided."
    )

    return {
        "node_type": normalized_type,
        "display_name": display_name,
        "category": category,
        "package_name": package_name,
        "repo_url": repo_url,
        "python_source_file": rel_source,
        "api_style": schema.get("api_style", "unknown"),
        "integration_status": status,
        "ast_scanner_hints": ast_hints,
        "js_files": js_files,
        "js_indicators": js_indicators,
        "schema": schema,
        "sample_node": clean_sample,
        "agent_prompt": "\n".join(agent_prompt_lines),
        "issue_fields": {
            "title": f"[Node Support]: {display_name} ({normalized_type})",
            "node_type": (
                f"{normalized_type} / {display_name}"
                if display_name and display_name != normalized_type
                else normalized_type
            ),
            "package_repo": repo_url or package_name,
            "node_details": issue_details,
            "sample_json": issue_sample,
        },
    }
