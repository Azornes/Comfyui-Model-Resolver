"""
Popular Models Database

Curated list of common models with known download URLs.
"""

import os
import re
from typing import Any, Dict, List, Optional, Set

from ..contracts import ModelCatalogEntry, SearchResult
from ..log_system import create_module_logger

log = create_module_logger(__name__)


from ..catalog_manager import CatalogManager
from ..network_utils import request_source_json
from ..path_utils import METADATA_DIR, get_filename_from_path, read_json_safe
from ..type_utils import build_model_result, normalize_alphanumeric_key

POPULAR_MODELS_FILE = os.path.join(METADATA_DIR, "popular-models.json")
POPULAR_MODELS_META_FILE = os.path.join(METADATA_DIR, "popular-models.meta.json")
MODEL_ALIASES_FILE = os.path.join(METADATA_DIR, "model-aliases.json")
BASE_MODELS_FILE = os.path.join(METADATA_DIR, "base-models.json")
BASE_MODELS_META_FILE = os.path.join(METADATA_DIR, "base-models.meta.json")

POPULAR_MODELS_SOURCE_URL = (
    "https://raw.githubusercontent.com/jnxmx/ComfyUI_HuggingFace_Downloader/main/metadata/popular-models.json"
)
POPULAR_MODELS_GITHUB_URL = (
    "https://github.com/jnxmx/ComfyUI_HuggingFace_Downloader/blob/main/metadata/popular-models.json"
)

popular_models_mgr = CatalogManager(POPULAR_MODELS_FILE, POPULAR_MODELS_META_FILE, "models")

# Cache for loaded data
_popular_models_cache: Optional[Dict] = None
_model_aliases_cache: Optional[Dict] = None
_base_models_aliases_cache: Optional[Dict[str, List[str]]] = None


def _load_popular_models() -> Dict[str, Any]:
    """Load popular models database."""
    global _popular_models_cache

    if _popular_models_cache is not None:
        return _popular_models_cache

    data = popular_models_mgr.read_data()
    raw_models = data.get("models", {})
    if isinstance(raw_models, list):
        models_dict = {}
        for item in raw_models:
            if isinstance(item, dict) and item.get("filename"):
                models_dict[item["filename"]] = item
        _popular_models_cache = models_dict
    elif isinstance(raw_models, dict):
        _popular_models_cache = raw_models
    else:
        _popular_models_cache = {}
    return _popular_models_cache


def _load_model_aliases() -> Dict[str, List[str]]:
    """Load model aliases database."""
    global _model_aliases_cache

    if _model_aliases_cache is not None:
        return _model_aliases_cache

    data = read_json_safe(MODEL_ALIASES_FILE, {})
    _model_aliases_cache = data.get("aliases", {})
    return _model_aliases_cache


base_models_mgr = CatalogManager(BASE_MODELS_FILE, BASE_MODELS_META_FILE, "base_models")


_raw_base_models_cache: Optional[List[Dict[str, Any]]] = None


def load_raw_base_models() -> List[Dict[str, Any]]:
    """Loads and caches the raw base models database."""
    global _raw_base_models_cache
    if _raw_base_models_cache is None:
        try:
            data = base_models_mgr.read_data()
            _raw_base_models_cache = data.get("base_models", [])
        except Exception as e:
            log.error(f"Error loading raw base models: {e}")
            _raw_base_models_cache = []
    return _raw_base_models_cache


def load_base_model_aliases() -> Dict[str, List[str]]:
    """Load and normalize base model aliases from base-models.json."""
    global _base_models_aliases_cache

    if _base_models_aliases_cache is not None:
        return _base_models_aliases_cache

    aliases_dict = {}
    try:
        base_models = load_raw_base_models()
        for model in base_models:
            name = model.get("name", "")
            normalized_name = normalize_alphanumeric_key(name)
            if not normalized_name:
                continue

            aliases = model.get("aliases", [])
            # Normalize each alias token and deduplicate
            normalized_tokens = []
            seen_tokens = set()
            for alias in aliases:
                if not alias:
                    continue
                normalized_alias = normalize_alphanumeric_key(alias)
                if normalized_alias and normalized_alias not in seen_tokens:
                    seen_tokens.add(normalized_alias)
                    normalized_tokens.append(normalized_alias)

            # Ensure normalized name itself is in preferred tokens if not already
            if normalized_name not in seen_tokens:
                normalized_tokens.append(normalized_name)

            aliases_dict[normalized_name] = normalized_tokens
    except Exception as e:
        log.error(f"Error loading base model aliases: {e}")

    # Fallback to hardcoded defaults if file is missing/corrupted
    if not aliases_dict:
        aliases_dict = {
            "zimage": ["zimage", "zimageturbo"],
            "pony": ["pony", "ponyxl"],
            "illustrious": ["illustrious", "illustriousxl"],
            "sdxl10": ["sdxl", "sdxl10", "sdxl100", "sdxl1"],
            "sd15": ["sd15", "sd1", "stablediffusion15"],
            "flux1d": ["flux", "flux1", "flux1d", "fluxdev"],
            "flux1s": ["flux1s", "fluxschnell"],
            "qwenimage": ["qwenimage"],
            "hunyuan1": ["hunyuan", "hunyuan1"],
            "wanvideo": ["wan", "wanvideo"],
            "noobai": ["noobai"],
            "hidream": ["hidream"],
        }

    _base_models_aliases_cache = aliases_dict
    return _base_models_aliases_cache


def get_popular_model_url(filename: str) -> Optional[ModelCatalogEntry]:
    """
    Look up a model filename in the popular models database.

    Args:
        filename: Model filename to look up

    Returns:
        Typed catalog entry with URL, type and directory if found
    """
    models = _load_popular_models()
    if not filename or not isinstance(filename, str):
        return None

    candidates = [filename]
    basename = get_filename_from_path(filename).strip()
    if basename and basename != filename:
        candidates.append(basename)

    aliases = _load_model_aliases()
    for candidate in candidates:
        # Direct lookup
        if candidate in models:
            try:
                return ModelCatalogEntry.from_mapping(
                    models[candidate],
                    filename=candidate,
                )
            except (TypeError, ValueError) as exc:
                log.warning(f"Invalid popular model entry for {candidate}: {exc}")
                return None

        # Try lowercase
        candidate_lower = candidate.lower()
        for name, info in models.items():
            if name.lower() == candidate_lower:
                try:
                    return ModelCatalogEntry.from_mapping(info, filename=name)
                except (TypeError, ValueError) as exc:
                    log.warning(f"Invalid popular model entry for {name}: {exc}")
                    return None

        # Try aliases
        for canonical, alias_list in aliases.items():
            if (
                candidate in alias_list
                or candidate_lower in [a.lower() for a in alias_list]
            ) and canonical in models:
                try:
                    return ModelCatalogEntry.from_mapping(
                        models[canonical],
                        filename=canonical,
                    ).with_extra(canonical_name=canonical)
                except (TypeError, ValueError) as exc:
                    log.warning(
                        f"Invalid popular model entry for {canonical}: {exc}"
                    )
                    return None

    return None


def search_popular_models(query: str, limit: int = 10) -> List[SearchResult]:
    """
    Search popular models database by filename pattern.

    Args:
        query: Search query (partial filename)
        limit: Maximum results to return

    Returns:
        Typed search results with URL information
    """
    models = _load_popular_models()
    query_lower = query.lower()

    results = []
    for name, info in models.items():
        if query_lower in name.lower():
            try:
                catalog_entry = ModelCatalogEntry.from_mapping(
                    info,
                    filename=name,
                )
            except (TypeError, ValueError) as exc:
                log.warning(f"Invalid popular model entry for {name}: {exc}")
                continue
            extra_fields = dict(catalog_entry.extra)
            catalog_source = extra_fields.pop("source", None)
            if catalog_source is not None:
                extra_fields.setdefault("catalog_source", catalog_source)
            results.append(
                build_model_result(
                    "popular",
                    filename=catalog_entry.filename or name,
                    name=catalog_entry.name or name,
                    url=catalog_entry.url or catalog_entry.download_url or "",
                    download_url=catalog_entry.download_url,
                    type=catalog_entry.model_type,
                    size=catalog_entry.size,
                    match_type=catalog_entry.match_type or "similar",
                    confidence=catalog_entry.confidence,
                    directory=catalog_entry.directory,
                    **extra_fields,
                )
            )

            if len(results) >= limit:
                break

    return results


def reload_databases():
    """Force reload of all databases."""
    global _popular_models_cache, _model_aliases_cache, _base_models_aliases_cache, _raw_base_models_cache
    _popular_models_cache = None
    _model_aliases_cache = None
    _base_models_aliases_cache = None
    _raw_base_models_cache = None
    from ..path_utils import clear_base_model_alias_cache
    clear_base_model_alias_cache()
    _load_popular_models()
    _load_model_aliases()
    load_base_model_aliases()




def get_base_models_config() -> Dict[str, Any]:
    """Return the raw base-models config (base_models array) for the frontend dropdown."""
    return _read_base_models_file()


def _read_base_models_file() -> Dict[str, Any]:
    return base_models_mgr.read_data()


def _read_base_models_meta() -> Dict[str, Any]:
    return base_models_mgr.read_meta()


def generate_aliases(name: str) -> List[str]:
    aliases = {name.lower()}

    # Replace dots, dashes, underscores with spaces, then normalize spaces
    normalized = re.sub(r"[\._\-]+", " ", name.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    aliases.add(normalized)
    version_trimmed = re.sub(r"(\d+)(?:[\s\._\-]+0)+(?!\d)", r"\1", normalized)
    aliases.add(version_trimmed)

    # Remove all spaces/dashes/dots/underscores
    collapsed = re.sub(r"[\s\._\-]+", "", name.lower())
    aliases.add(collapsed)
    aliases.add(re.sub(r"[\s\._\-]+", "", version_trimmed))

    # If there are dots/dashes/underscores, add specific clean replacements
    if "." in name:
        aliases.add(name.lower().replace(".", ""))
        aliases.add(name.lower().replace(".", " "))
    if "-" in name:
        aliases.add(name.lower().replace("-", ""))
        aliases.add(name.lower().replace("-", " "))
    if "_" in name:
        aliases.add(name.lower().replace("_", ""))
        aliases.add(name.lower().replace("_", " "))

    # Extract first word if it has multiple words
    words = name.lower().split()
    if len(words) > 1:
        first_word = words[0]
        if len(first_word) > 2 and first_word not in {"stable", "flux", "pony", "sdxl"}:
            aliases.add(first_word)

    return sorted(list({a for a in aliases if len(a) > 1}))


def _collect_normalized_base_model_tokens(base_models: List[Dict[str, Any]]) -> Set[str]:
    """Collect normalized names and aliases from the base-model catalog."""
    normalized_tokens = set()
    for model in base_models:
        normalized_tokens.add(normalize_alphanumeric_key(model.get("name", "")))
        for alias in model.get("aliases", []):
            normalized_tokens.add(normalize_alphanumeric_key(alias))
    return normalized_tokens


def _fetch_civitai_enums(*, raise_on_error: bool = False):
    """Fetch CivitAI enum data using the shared source request configuration."""
    request_kwargs = {
        "timeout": 15,
        "log_name": "CivitAI Enums",
    }
    if raise_on_error:
        request_kwargs["raise_on_error"] = True
    return request_source_json(
        "https://civitai.com/api/v1/enums",
        **request_kwargs,
    )


def get_base_models_status(check_remote: bool = False) -> Dict[str, Any]:
    """Return local base-models metadata and optionally compare with CivitAI."""
    local_data = _read_base_models_file()
    base_models = local_data.get("base_models", [])
    meta = _read_base_models_meta()

    local_count = len(base_models)
    local_updated_at = meta.get("updated_at") or ""

    status = {
        "local_count": local_count,
        "local_updated_at": local_updated_at,
        "remote_checked_at": meta.get("last_checked_at") or "",
        "update_available": False,
    }

    if check_remote:
        try:
            # Fetch from CivitAI API using unified helper
            enums = _fetch_civitai_enums()
            if enums:
                remote_models = enums.get("BaseModel", [])

                # Check if there are new models by comparing normalized names and aliases
                all_existing_normalized = _collect_normalized_base_model_tokens(base_models)

                new_models_found = False
                for remote_name in remote_models:
                    norm_remote = normalize_alphanumeric_key(remote_name)
                    if norm_remote and norm_remote not in all_existing_normalized:
                        new_models_found = True
                        break

                from ..type_utils import utc_now_iso
                status.update({
                    "remote_checked_at": utc_now_iso(),
                    "update_available": new_models_found
                })
        except Exception as e:
            log.warning(f"Error checking remote base models: {e}")

    return status


def update_base_models_from_remote() -> Dict[str, Any]:
    """Fetch live BaseModel enums from CivitAI and merge into base-models.json."""
    enums = _fetch_civitai_enums(raise_on_error=True)
    if not enums:
        raise ValueError("CivitAI enums did not return a valid response")
    remote_names = enums.get("BaseModel", [])
    if not remote_names or not isinstance(remote_names, list):
        raise ValueError("CivitAI enums did not return a valid BaseModel list")

    local_data = _read_base_models_file()
    base_models = local_data.get("base_models", [])

    # 1. Build a set of all normalized aliases currently in base-models.json
    all_known_normalized = _collect_normalized_base_model_tokens(base_models)

    updated_models = list(base_models)
    new_added_count = 0
    new_added_names = []

    for name in remote_names:
        norm_name = normalize_alphanumeric_key(name)
        if not norm_name:
            continue

        # If the normalized name is already a known alias or name, skip it
        if norm_name in all_known_normalized:
            continue

        # Generate candidate aliases
        candidates = generate_aliases(name)

        # Filter out aliases that are already registered/known
        filtered_aliases = []
        for alias in candidates:
            norm_alias = normalize_alphanumeric_key(alias)
            if norm_alias not in all_known_normalized:
                filtered_aliases.append(alias)
                all_known_normalized.add(norm_alias)

        # If we have valid aliases, add the new base model entry
        if filtered_aliases:
            if name.lower() not in [a.lower() for a in filtered_aliases]:
                filtered_aliases.insert(0, name)
                all_known_normalized.add(norm_name)

            updated_models.append({
                "name": name,
                "aliases": filtered_aliases
            })
            new_added_count += 1
            new_added_names.append(name)

    from ..type_utils import utc_now_iso
    now_str = utc_now_iso()
    meta = {
        "updated_at": now_str,
        "last_checked_at": now_str,
        "local_count": len(updated_models),
        "new_models_added": new_added_count,
        "new_models_added_list": new_added_names,
    }
    base_models_mgr.sync_catalog({"base_models": updated_models}, meta, indent=2)
    reload_databases()

    return {
        "local_count": len(updated_models),
        "local_updated_at": now_str,
        "new_models_added": new_added_count,
        "new_models_added_list": new_added_names,
        "updated": True
    }



def get_popular_models_status(check_remote: bool = False) -> Dict[str, Any]:
    """Return local popular-models metadata and optionally compare with remote."""
    models = _load_popular_models()
    meta = popular_models_mgr.read_meta()

    local_count = len(models) if isinstance(models, (dict, list)) else 0
    local_updated_at = meta.get("updated_at") or ""

    status = {
        "source_url": POPULAR_MODELS_SOURCE_URL,
        "github_url": POPULAR_MODELS_GITHUB_URL,
        "local_count": local_count,
        "local_updated_at": local_updated_at,
        "remote_checked_at": meta.get("last_checked_at") or "",
        "update_available": False,
    }

    if check_remote:
        try:
            from ..type_utils import utc_now_iso
            request_kwargs = {
                "timeout": 15,
                "log_name": "Popular Models Remote Check",
            }
            remote_data = request_source_json(POPULAR_MODELS_SOURCE_URL, **request_kwargs)
            if remote_data and isinstance(remote_data, dict):
                remote_models = remote_data.get("models", {})
                remote_count = len(remote_models) if isinstance(remote_models, (dict, list)) else 0
                now_str = utc_now_iso()
                update_available = remote_count > local_count or (remote_count > 0 and local_count == 0)
                status.update({
                    "remote_checked_at": now_str,
                    "remote_count": remote_count,
                    "update_available": update_available,
                })
        except Exception as e:
            log.warning(f"Error checking remote popular models: {e}")

    return status


def update_popular_models_from_remote() -> Dict[str, Any]:
    """Fetch live popular-models database from remote and save to popular-models.json."""
    from ..type_utils import utc_now_iso
    request_kwargs = {
        "timeout": 60,
        "log_name": "Popular Models Remote Update",
        "raise_on_error": True,
    }
    remote_data = request_source_json(POPULAR_MODELS_SOURCE_URL, **request_kwargs)
    if not remote_data or not isinstance(remote_data, dict):
        raise ValueError("Remote source did not return a valid popular models catalog")

    models = remote_data.get("models", {})
    if not models:
        raise ValueError("Remote source returned an empty models catalog")

    now_str = utc_now_iso()
    count = len(models) if isinstance(models, (dict, list)) else 0
    meta = {
        "updated_at": now_str,
        "last_checked_at": now_str,
        "local_count": count,
        "source": "remote_update",
        "source_url": POPULAR_MODELS_SOURCE_URL,
    }
    popular_models_mgr.sync_catalog(remote_data, meta, indent=2)
    reload_databases()

    return {
        "local_count": count,
        "local_updated_at": now_str,
        "updated": True,
    }
