"""Low-level aria2 helpers used by the downloader facade."""

import socket
from typing import Any, Dict, Optional

from ..log_system import create_module_logger
from .dependencies import require_download_dependencies
from .state import create_initial_progress

log = create_module_logger("core.downloader")


class Aria2Error(RuntimeError):
    """Raised when the aria2 backend cannot start or process a request."""


def try_certifi_ca_path(*, dependencies: Any = None) -> str:
    """Return certifi's CA bundle path when it is available."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    try:
        import certifi  # type: ignore

        path = certifi.where()
        return path if path and facade.os.path.isfile(path) else ""
    except Exception:
        return ""


def resolve_proxy_url(
    settings: Optional[Dict[str, Any]] = None,
    *,
    dependencies: Any = None,
) -> str:
    """Resolve active proxy URL from settings, environment variables, or system settings."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    active_settings = (
        settings if isinstance(settings, dict) else facade.load_settings()
    )
    configured = str(
        active_settings.get("proxy_url")
        or active_settings.get("proxy")
        or ""
    ).strip()
    if configured:
        return configured

    for env_var in (
        "ALL_PROXY",
        "all_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "HTTP_PROXY",
        "http_proxy",
    ):
        val = facade.os.environ.get(env_var, "").strip()
        if val:
            return val

    try:
        import urllib.request

        proxies = urllib.request.getproxies()
        return proxies.get("https") or proxies.get("http") or proxies.get("all") or ""
    except Exception:
        return ""


def resolve_aria2c_executable(
    settings: Optional[Dict[str, Any]] = None,
    *,
    dependencies: Any = None,
) -> str:
    """Resolve aria2c while restricting explicit paths to the managed install."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    active_settings = (
        settings if isinstance(settings, dict) else facade.load_settings()
    )
    configured = str(active_settings.get("aria2c_path") or "").strip()
    candidate = facade.os.path.expandvars(
        facade.os.path.expanduser(configured or "aria2c")
    )
    expected_names = {"aria2c", "aria2c.exe"}
    candidate_name = facade.get_filename_from_path(candidate).lower()
    has_path_component = bool(
        facade.os.path.isabs(candidate)
        or facade.os.path.dirname(candidate)
        or "/" in candidate
        or "\\" in candidate
    )

    if has_path_component:
        if (
            candidate_name in expected_names
            and facade.os.path.isfile(candidate)
            and facade.is_path_within(candidate, facade.MANAGED_ARIA2_ROOT)
        ):
            return facade.os.path.realpath(facade.os.path.abspath(candidate))
        raise Aria2Error(
            "Custom aria2c paths are restricted to the managed Model Resolver install. "
            "Use the built-in aria2 installer or place aria2c on PATH."
        )

    if candidate_name in expected_names:
        resolved = facade.shutil.which(candidate)
        if resolved and facade.get_filename_from_path(resolved).lower() in expected_names:
            return facade.os.path.realpath(facade.os.path.abspath(resolved))

    raise Aria2Error(
        "aria2c executable was not found. Use the built-in installer or place aria2c on PATH."
    )


def find_free_port() -> int:
    """Return an unused local TCP port for the aria2 RPC endpoint."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        return int(sock.getsockname()[1])


def parse_aria2_int(value: Any) -> int:
    """Parse an aria2 numeric field without propagating malformed values."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


ARIA2_IMPORTANT_STDERR_MARKERS = (
    "write disk cache flush failure",
    "error when trying to flush write cache",
    "failed to write into the file",
    "failed to open the file",
    "failed to seek the file",
    "no space left on device",
    "not enough space on the disk",
    "input/output error",
    "permission denied",
    "access is denied",
    "disk quota exceeded",
)

MAX_ARIA2_URL_RECOVERY_ATTEMPTS = 2


def is_aria2_important_stderr(line: str) -> bool:
    """Identify critical disk or permission error messages in aria2's stderr."""
    lowered = line.lower()
    return any(marker in lowered for marker in ARIA2_IMPORTANT_STDERR_MARKERS)


def is_aria2_recoverable_url_error(error: Any) -> bool:
    """Identify aria2 transfer errors that may be resolved by refreshing a signed URL."""
    message = str(error or "").lower()
    return (
        "no uri available" in message
        or "403 forbidden" in message
        or "401 unauthorized" in message
        or "410 gone" in message
        or "status code 403" in message
        or "status code 401" in message
        or "bad or unexpected: 403" in message
        or "bad or unexpected: 401" in message
    )


def drain_aria2_stderr(
    process: Any,
    recent_lines: Any = None,
    *,
    dependencies: Any = None,
) -> None:
    """Continuously drain aria2's stderr pipe so it never saturates Windows pipe buffers."""
    if not process or not getattr(process, "stderr", None):
        return
    stderr = process.stderr
    try:
        while True:
            raw_line = stderr.readline()
            if not raw_line:
                break
            if isinstance(raw_line, bytes):
                line = raw_line.decode("utf-8", errors="replace").rstrip()
            else:
                line = str(raw_line).rstrip()
            if not line:
                continue
            if recent_lines is not None:
                try:
                    recent_lines.append(line)
                except Exception:
                    pass
            if is_aria2_important_stderr(line):
                log.warning(f"aria2: {line}")
            else:
                log.debug(f"aria2 stderr: {line}")
    except Exception:
        pass
    finally:
        try:
            if stderr and not getattr(stderr, "closed", False):
                stderr.close()
        except Exception:
            pass


def is_aria2_missing_control_file_error(error: Any) -> bool:
    """Identify aria2's stale-output error caused by a missing .aria2 file."""
    message = str(error or "").lower()
    return (
        "control file" in message
        and "does not exist" in message
        and "allow-overwrite" in message
    )


def resolve_aria2_completed_path(status: Dict[str, Any], default_path: str) -> str:
    """Use aria2's completed file path when it reports one."""
    files = status.get("files")
    if isinstance(files, list) and files:
        first = files[0]
        if isinstance(first, dict):
            candidate = first.get("path")
            if isinstance(candidate, str) and candidate:
                return candidate
    return default_path


def _remove_partial_path(
    facade: Any,
    path: str,
    *,
    attempts: int = 1,
    retry_delay: float = 0.0,
    log_prefix: str,
) -> bool:
    """Remove one partial path, optionally retrying while it is locked."""
    if not path:
        return True

    attempts = max(1, int(attempts or 1))
    last_error: Optional[Exception] = None
    for attempt in range(attempts):
        try:
            if not facade.os.path.exists(path):
                return True
            facade.os.remove(path)
            return True
        except Exception as exc:
            last_error = exc
            if attempt + 1 < attempts:
                facade.time.sleep(retry_delay)

    log.warning(f"{log_prefix} {path}: {last_error}")
    return False


def delete_partial_download_files(
    dest_path: str,
    *,
    dependencies: Any = None,
) -> None:
    """Delete an incomplete model and its aria2 control sidecar."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    for path in (dest_path, f"{dest_path}.aria2"):
        _remove_partial_path(
            facade,
            path,
            log_prefix="Could not delete incomplete download file",
        )


def delete_python_partial_download_file(
    partial_path: str,
    *,
    dependencies: Any = None,
) -> None:
    """Remove a partial Python download without touching the final model path."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    _remove_partial_path(
        facade,
        partial_path,
        log_prefix="Could not delete incomplete Python download file",
    )


def delete_xet_partial_file(
    partial_path: str,
    attempts: int = 5,
    *,
    dependencies: Any = None,
) -> bool:
    """Delete a stopped Xet partial file, retrying while Windows releases it."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    return _remove_partial_path(
        facade,
        partial_path,
        attempts=attempts,
        retry_delay=0.25,
        log_prefix="Could not delete incomplete Xet file",
    )


def delete_badsha_download(
    download_id: str = "",
    path: Optional[str] = None,
    *,
    dependencies: Any = None,
) -> Dict[str, Any]:
    """Delete a corrupted download with .badsha suffix and its associated metadata."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    target_bad_path = ""

    if download_id:
        with facade.download_lock:
            progress = facade.download_progress.get(download_id, {})
            target_bad_path = progress.get("bad_path") or ""
            if not target_bad_path:
                candidate = progress.get("path") or ""
                if candidate.lower().endswith(".badsha"):
                    target_bad_path = candidate
                elif candidate and facade.os.path.isfile(f"{candidate}.badsha"):
                    target_bad_path = f"{candidate}.badsha"

    if not target_bad_path and path:
        cand = str(path).strip()
        if cand.lower().endswith(".badsha"):
            target_bad_path = cand
        elif cand and facade.os.path.isfile(f"{cand}.badsha"):
            target_bad_path = f"{cand}.badsha"
        elif cand:
            target_bad_path = cand

    if not target_bad_path:
        if download_id:
            with facade.download_lock:
                facade.download_progress.pop(download_id, None)
                facade.cancelled_downloads.discard(download_id)
            remove_persisted = getattr(facade, "remove_persisted_download", None)
            if callable(remove_persisted):
                try:
                    remove_persisted(download_id)
                except Exception:
                    pass
            return {
                "success": True,
                "already_removed": True,
                "message": "Corrupted download already removed",
                "removed_files": [],
            }
        return {"success": False, "error": "No .badsha file path found"}

    raw_normalized = facade.os.path.normpath(target_bad_path)
    normalized = facade.os.path.realpath(facade.os.path.abspath(raw_normalized))
    if (
        not raw_normalized.lower().endswith(".badsha")
        or not normalized.lower().endswith(".badsha")
    ):
        return {
            "success": False,
            "error": "Only files ending with .badsha can be deleted through this operation",
        }

    from ..path_utils import (
        get_configured_model_roots as _default_get_configured_model_roots,
    )
    from ..path_utils import (
        is_path_in_configured_model_roots as _default_is_path_in_configured_model_roots,
    )
    from ..path_utils import (
        is_path_within as _default_is_path_within,
    )

    check_roots = (
        getattr(facade, "is_path_in_configured_model_roots", None)
        or _default_is_path_in_configured_model_roots
    )
    get_roots = (
        getattr(facade, "get_configured_model_roots", None)
        or _default_get_configured_model_roots
    )
    check_within = getattr(facade, "is_path_within", None) or _default_is_path_within

    in_model_roots = bool(check_roots(normalized))
    if not in_model_roots:
        configured_roots = get_roots() if callable(get_roots) else []
        allow_temp_fallback = False
        if not configured_roots:
            import tempfile

            temp_dir = facade.os.path.realpath(
                facade.os.path.abspath(tempfile.gettempdir())
            )
            allow_temp_fallback = bool(check_within(normalized, temp_dir))
        if not allow_temp_fallback:
            return {
                "success": False,
                "error": "Access denied: file is outside configured model directories",
            }

    removed_files = []
    candidates = [
        normalized,
        f"{normalized}.aria2",
        f"{normalized}.modelresolver.json",
    ]
    if normalized.lower().endswith(".badsha"):
        original_base = normalized[:-7]
        sidecar_orig = facade.get_model_resolver_sidecar_path(original_base)
        if sidecar_orig and facade.os.path.isfile(sidecar_orig):
            meta = facade.read_json_safe(sidecar_orig, {})
            if isinstance(meta, dict) and meta.get("sha256_verified") is False:
                candidates.append(sidecar_orig)

    for p in candidates:
        if facade.os.path.isfile(p):
            try:
                facade.os.remove(p)
                removed_files.append(p)
                log.info(f"Deleted corrupted download artifact: {p}")
            except OSError as exc:
                log.warning(f"Could not remove {p}: {exc}")

    if download_id:
        with facade.download_lock:
            if download_id in facade.download_progress:
                facade.download_progress.pop(download_id, None)
            facade.cancelled_downloads.discard(download_id)

    remove_persisted = getattr(facade, "remove_persisted_download", None)
    if callable(remove_persisted) and download_id:
        try:
            remove_persisted(download_id)
        except Exception:
            pass

    invalidate_fn = getattr(facade, "invalidate_model_caches", None)
    if callable(invalidate_fn):
        try:
            invalidate_fn()
        except Exception:
            pass

    return {
        "success": True,
        "removed_files": removed_files,
        "path": normalized,
    }


def aria2_action_error_is_ok(status: str, message: str) -> bool:
    """Recognize idempotent aria2 pause/resume errors."""
    lowered = str(message or "").lower()
    if status == "paused":
        return "already paused" in lowered or "is paused" in lowered
    if status == "downloading":
        return "not paused" in lowered or "has not been paused" in lowered
    return False


def resolve_download_url_for_aria2(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    *,
    dependencies: Any = None,
) -> tuple[str, Dict[str, str]]:
    """Preflight an aria2 URL and validate every redirect before RPC handoff."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    request_headers = facade.build_download_headers(url, headers)
    source_host = facade.urlparse(str(url or "")).hostname
    is_huggingface_source = facade.host_matches_domain(
        source_host,
        "huggingface.co",
    )
    response = None
    try:
        response, resolved_url, resolved_headers = facade.request_public_url(
            "GET",
            url,
            headers=request_headers,
            timeout=20,
            stream=True,
            trusted_sensitive_redirect_hosts=(
                facade.HF_XET_ARIA2_AUTH_HOSTS
                if is_huggingface_source
                else None
            ),
            trusted_sensitive_redirect_headers=(
                {"authorization"} if is_huggingface_source else None
            ),
        )
        response.raise_for_status()
        return resolved_url, resolved_headers
    finally:
        if response is not None:
            response.close()


def read_aria2_version(executable: str, *, dependencies: Any = None) -> str:
    """Read the installed aria2 version without raising process errors."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    if not executable:
        return ""
    try:
        kwargs: Dict[str, Any] = {}
        if facade.os.name == "nt":
            kwargs["creationflags"] = getattr(
                facade.subprocess,
                "CREATE_NO_WINDOW",
                0,
            )
        result = facade.subprocess.run(
            [executable, "--version"],
            stdout=facade.subprocess.PIPE,
            stderr=facade.subprocess.STDOUT,
            text=True,
            timeout=5,
            check=False,
            **kwargs,
        )
    except Exception:
        return ""

    first_line = ""
    for line in str(result.stdout or "").splitlines():
        text = line.strip()
        if text:
            first_line = text
            break
    if not first_line:
        return ""

    for token in first_line.replace(",", " ").split():
        if token and token[0].isdigit():
            return token
    return first_line


def get_aria2_status(
    settings: Optional[Dict[str, Any]] = None,
    *,
    dependencies: Any = None,
) -> Dict[str, Any]:
    """Return aria2 availability, daemon and active-transfer information."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    active_settings = (
        settings if isinstance(settings, dict) else facade.load_settings()
    )
    configured_path = str(active_settings.get("aria2c_path") or "").strip()
    try:
        resolved_path = facade._resolve_aria2c_executable(
            active_settings,
        )
        available = True
        version = facade._read_aria2_version(
            resolved_path,
        )
        error = ""
    except Exception as exc:
        resolved_path = ""
        available = False
        version = ""
        error = str(exc)

    with facade.aria2_lock:
        process = facade.aria2_process
        running = process is not None and process.poll() is None
        if not running and process is not None:
            facade.aria2_process = None
            facade.aria2_process_started_by_resolver = False
        managed = bool(running and facade.aria2_process_started_by_resolver)
        active_transfers = len(facade.aria2_transfers)

    return {
        "backend": facade._download_backend_from_settings(active_settings),
        "configured_path": configured_path,
        "resolved_path": resolved_path,
        "available": available,
        "version": version,
        "running": running,
        "managed": managed,
        "can_stop": bool(managed and active_transfers == 0),
        "active_transfers": active_transfers,
        "auto_stop_enabled": bool(active_settings.get("aria2_auto_stop_daemon", True)),
        "idle_stop_seconds": facade.ARIA2_IDLE_STOP_SECONDS,
        "error": error,
    }


def aria2_rpc(
    method: str,
    params: Optional[list[Any]] = None,
    *,
    dependencies: Any = None,
) -> Any:
    """Call the local aria2 JSON-RPC endpoint."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    if not facade.aria2_rpc_url:
        raise Aria2Error("aria2 RPC endpoint is not initialized")

    payload = {
        "jsonrpc": "2.0",
        "id": facade.secrets.token_hex(8),
        "method": method,
        "params": [f"token:{facade.aria2_rpc_secret}", *(params or [])],
    }
    with facade.aria2_rpc_lock:
        response = facade.requests.post(
            facade.aria2_rpc_url,
            json=payload,
            timeout=facade.ARIA2_RPC_TIMEOUT,
        )
        text = response.text
        try:
            body = response.json()
        except ValueError as exc:
            raise Aria2Error(
                f"aria2 RPC returned non-JSON response ({response.status_code}): {text[:300]}"
            ) from exc

        if "error" in body:
            error = body.get("error") or {}
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise Aria2Error(message or f"aria2 RPC {method} failed")

        if response.status_code != 200:
            raise Aria2Error(
                f"aria2 RPC {method} returned HTTP {response.status_code}: {text[:300]}"
            )

        return body.get("result")


def aria2_ping(*, dependencies: Any = None) -> bool:
    """Check whether the local aria2 RPC endpoint responds."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    try:
        result = facade._aria2_rpc(
            "aria2.getVersion",
            [],
        )
        return isinstance(result, dict)
    except Exception:
        return False


def cancel_aria2_idle_timer_locked(*, dependencies: Any = None) -> None:
    """Cancel the pending idle timer while holding the aria2 lock."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    if facade.aria2_idle_timer is not None:
        facade.aria2_idle_timer.cancel()
        facade.aria2_idle_timer = None


def aria2_has_active_transfers_locked(*, dependencies: Any = None) -> bool:
    """Return whether aria2 has active resolver-owned transfers."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    return bool(facade.aria2_transfers)


def stop_aria2_daemon(
    reason: str = "manual",
    *,
    dependencies: Any = None,
) -> Dict[str, Any]:
    """Stop the aria2 RPC process started by Model Resolver."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    with facade.aria2_lock:
        facade._cancel_aria2_idle_timer_locked()
        process = facade.aria2_process
        running = process is not None and process.poll() is None
        if not running:
            facade.aria2_process = None
            facade.aria2_rpc_url = ""
            facade.aria2_rpc_secret = ""
            facade.aria2_process_started_by_resolver = False
            return {
                "success": True,
                "stopped": False,
                "message": "aria2 daemon is not running",
            }

        if not facade.aria2_process_started_by_resolver:
            return {
                "success": False,
                "stopped": False,
                "error": "This aria2 daemon was not started by Model Resolver.",
            }

        if facade._aria2_has_active_transfers_locked():
            return {
                "success": False,
                "stopped": False,
                "error": "aria2 daemon has active downloads.",
            }

        try:
            process.terminate()
            process.wait(timeout=5)
        except Exception:
            try:
                process.kill()
                process.wait(timeout=2)
            except Exception:
                pass

        try:
            if getattr(process, "stderr", None) and not getattr(process.stderr, "closed", False):
                process.stderr.close()
        except Exception:
            pass

        facade.aria2_process = None
        facade.aria2_rpc_url = ""
        facade.aria2_rpc_secret = ""
        facade.aria2_process_started_by_resolver = False

    log.info(f"aria2 RPC daemon stopped ({reason})")
    return {"success": True, "stopped": True, "message": "aria2 daemon stopped"}


def start_aria2_daemon(
    settings: Optional[Dict[str, Any]] = None,
    *,
    dependencies: Any = None,
) -> Dict[str, Any]:
    """Start the aria2 RPC process without creating a download."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    active_settings = (
        settings if isinstance(settings, dict) else facade.load_settings()
    )
    try:
        facade._ensure_aria2_daemon(
            active_settings,
        )
        status = facade.get_aria2_status(
            active_settings,
        )
        return {
            **status,
            "success": True,
            "started": bool(status.get("running")),
            "message": "aria2 daemon is running",
        }
    except Exception as exc:
        try:
            status = facade.get_aria2_status(
                active_settings,
            )
        except Exception:
            status = {}
        return {
            **status,
            "success": False,
            "started": False,
            "error": str(exc),
        }


def aria2_idle_stop_worker(*, dependencies: Any = None) -> None:
    """Stop a resolver-owned daemon after its idle timeout."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    with facade.aria2_lock:
        facade.aria2_idle_timer = None

    settings = facade.load_settings()
    if not settings.get("aria2_auto_stop_daemon", True):
        return
    with facade.aria2_lock:
        process = facade.aria2_process
        running = process is not None and process.poll() is None
        if (
            not running
            or not facade.aria2_process_started_by_resolver
            or facade._aria2_has_active_transfers_locked()
        ):
            return
    facade.stop_aria2_daemon(reason="idle")


def schedule_aria2_idle_stop(*, dependencies: Any = None) -> None:
    """Schedule daemon shutdown when no resolver transfer remains active."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    settings = facade.load_settings()
    if not settings.get("aria2_auto_stop_daemon", True):
        return
    with facade.aria2_lock:
        facade._cancel_aria2_idle_timer_locked()
        process = facade.aria2_process
        running = process is not None and process.poll() is None
        if (
            not running
            or not facade.aria2_process_started_by_resolver
            or facade._aria2_has_active_transfers_locked()
        ):
            return
        facade.aria2_idle_timer = facade.threading.Timer(
            facade.ARIA2_IDLE_STOP_SECONDS,
            facade._aria2_idle_stop_worker,
        )
        facade.aria2_idle_timer.daemon = True
        facade.aria2_idle_timer.start()


def ensure_aria2_daemon(
    settings: Optional[Dict[str, Any]] = None,
    *,
    dependencies: Any = None,
) -> None:
    """Start or reuse the resolver-owned aria2 daemon."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    active_settings = (
        settings if isinstance(settings, dict) else facade.load_settings()
    )
    with facade.aria2_lock:
        facade._cancel_aria2_idle_timer_locked()
        process = facade.aria2_process
        if (
            process is not None
            and process.poll() is None
            and facade._aria2_ping()
        ):
            return

        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except Exception:
                pass
        if (
            process is not None
            and getattr(process, "stderr", None)
            and not getattr(process.stderr, "closed", False)
        ):
            try:
                process.stderr.close()
            except Exception:
                pass
        facade.aria2_process = None
        facade.aria2_process_started_by_resolver = False

        executable = facade._resolve_aria2c_executable(
            active_settings,
        )
        port = facade._find_free_port()
        facade.aria2_rpc_secret = facade.secrets.token_hex(16)
        facade.aria2_rpc_url = f"http://127.0.0.1:{port}/jsonrpc"

        command = [
            executable,
            "--enable-rpc=true",
            "--rpc-listen-all=false",
            f"--rpc-listen-port={port}",
            f"--rpc-secret={facade.aria2_rpc_secret}",
            "--check-certificate=true",
            "--allow-overwrite=true",
            "--auto-file-renaming=false",
            "--file-allocation=none",
            "--max-concurrent-downloads=5",
            "--continue=true",
            "--daemon=false",
            "--quiet=true",
            f"--stop-with-process={facade.os.getpid()}",
        ]
        ca_cert = facade._try_certifi_ca_path()
        if ca_cert:
            command.insert(5, f"--ca-certificate={ca_cert}")

        creationflags = 0
        if facade.os.name == "nt":
            creationflags = getattr(facade.subprocess, "CREATE_NO_WINDOW", 0)

        log.info(f"Starting aria2 RPC daemon from {executable}")
        facade.aria2_recent_stderr = facade.deque(maxlen=50)
        facade.aria2_process = facade.subprocess.Popen(
            command,
            stdout=facade.subprocess.DEVNULL,
            stderr=facade.subprocess.PIPE,
            creationflags=creationflags,
        )
        facade.aria2_process_started_by_resolver = True

        drain_thread = facade.threading.Thread(
            target=facade._drain_aria2_stderr,
            args=(facade.aria2_process, facade.aria2_recent_stderr),
            daemon=True,
            name="aria2-stderr-drain",
        )
        drain_thread.start()

        start_time = facade.time.time()
        last_error = ""
        while facade.time.time() - start_time < 10:
            process = facade.aria2_process
            if process.poll() is not None:
                facade.time.sleep(0.05)
                recent = getattr(facade, "aria2_recent_stderr", None)
                stderr = "\n".join(recent) if recent else ""
                raise Aria2Error(
                    "aria2 RPC process exited early with code "
                    f"{process.returncode}: {stderr.strip()}"
                )
            try:
                if facade._aria2_ping():
                    return
            except Exception as exc:
                last_error = str(exc)
            facade.time.sleep(0.2)

        raise Aria2Error(
            "Timed out waiting for aria2 RPC to become ready"
            f"{': ' + last_error if last_error else ''}"
        )


def recover_aria2_missing_control_file(
    download_id: str,
    gid: str,
    settings: Optional[Dict[str, Any]] = None,
    *,
    dependencies: Any = None,
) -> bool:
    """Restart a stale resolver daemon when a download loses its control file."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    with facade.aria2_lock:
        other_transfers = [
            active_id
            for active_id in facade.aria2_transfers
            if active_id != download_id
        ]
        if other_transfers:
            log.warning(
                "Skipping automatic aria2 recovery because other downloads are active: "
                f"{', '.join(other_transfers)}"
            )
            return False
        facade.aria2_transfers.pop(download_id, None)

    try:
        if gid:
            try:
                facade._aria2_rpc(
                    "aria2.removeDownloadResult",
                    [gid],
                )
            except Exception as exc:
                log.debug(f"Could not remove stale aria2 result {gid}: {exc}")

        stopped = facade.stop_aria2_daemon(reason="stale-control-file")
        if not stopped.get("success"):
            log.warning(
                "Could not restart aria2 for stale control-file recovery: "
                f"{stopped.get('error') or stopped.get('message') or 'unknown error'}"
            )
            return False

        facade._ensure_aria2_daemon(settings)
        log.info(
            "Restarted aria2 after detecting a missing control file; "
            f"retrying download {download_id}"
        )
        return True
    except Exception as exc:
        log.warning(f"Automatic aria2 recovery failed for {download_id}: {exc}")
        return False


def aria2_tell_status(gid: str, *, dependencies: Any = None) -> Dict[str, Any]:
    """Read an aria2 transfer status with retries for transient resets."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    keys = [
        "gid",
        "status",
        "totalLength",
        "completedLength",
        "downloadSpeed",
        "connections",
        "errorMessage",
        "files",
    ]
    for attempt in range(facade.ARIA2_STATUS_RPC_RETRIES):
        try:
            result = facade._aria2_rpc(
                "aria2.tellStatus",
                [gid, keys],
            )
            return result if isinstance(result, dict) else {}
        except (facade.requests.exceptions.ConnectionError, facade.requests.exceptions.Timeout):
            if attempt + 1 >= facade.ARIA2_STATUS_RPC_RETRIES:
                raise
            log.debug(
                f"Retrying aria2 status RPC for {gid} "
                f"({attempt + 2}/{facade.ARIA2_STATUS_RPC_RETRIES})"
            )
            facade.time.sleep(facade.ARIA2_STATUS_RPC_RETRY_DELAY * (attempt + 1))

    return {}


def download_file_with_aria2(
    url: str,
    dest_path: str,
    download_id: str,
    headers: Optional[Dict[str, str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    category: str = "",
    *,
    expected_sha256: Optional[str] = None,
    dependencies: Any = None,
) -> Dict[str, Any]:
    """Download a file with an aria2c JSON-RPC process."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    settings = facade.load_settings()
    result = {
        "success": False,
        "download_id": download_id,
        "path": dest_path,
        "error": None,
        "size": 0,
    }
    start_time = facade.time.time()
    filename = facade.get_filename_from_path(dest_path)
    expected_sha256 = (
        expected_sha256 or facade._extract_expected_sha256(metadata)
    )
    max_url_recovery = getattr(
        facade,
        "MAX_ARIA2_URL_RECOVERY_ATTEMPTS",
        MAX_ARIA2_URL_RECOVERY_ATTEMPTS,
    )
    url_recovery_attempts = 0

    with facade.download_lock:
        facade.download_progress[download_id] = create_initial_progress(
            url=url,
            path=dest_path,
            filename=filename,
            directory=facade.os.path.dirname(dest_path),
            download_backend="aria2",
            start_time=start_time,
        )

    try:
        coordinator_fn = getattr(facade, "get_rate_limit_coordinator", None)
        if callable(coordinator_fn):
            rl = coordinator_fn()
            if rl.is_rate_limited(url):
                cooldown = int(rl.get_cooldown(url))
                if cooldown > 0:
                    error_msg = f"Rate limit exceeded (HTTP 429): please retry after {cooldown}s."
                    with facade.download_lock:
                        facade.download_progress[download_id]["status"] = "error"
                        facade.download_progress[download_id]["error"] = error_msg
                        facade.download_progress[download_id]["speed"] = 0
                    result["error"] = error_msg
                    log.error(f"✗ aria2 download deferred: {filename}")
                    log.error(f"Error: {error_msg}")
                    return result

        guard_fn = getattr(facade, "get_connectivity_guard", None)
        if callable(guard_fn):
            guard = guard_fn()
            if guard.is_offline(url):
                cooldown = int(guard.get_offline_cooldown(url))
                error_msg = f"Network offline: destination in connectivity cooldown ({cooldown}s remaining)."
                with facade.download_lock:
                    facade.download_progress[download_id]["status"] = "error"
                    facade.download_progress[download_id]["error"] = error_msg
                    facade.download_progress[download_id]["speed"] = 0
                result["error"] = error_msg
                log.error(f"✗ aria2 download failed: {filename}")
                log.error(f"Error: {error_msg}")
                return result

        facade.os.makedirs(facade.os.path.dirname(dest_path), exist_ok=True)
        facade._ensure_aria2_daemon(
            settings,
        )
        aria2_url, request_headers = facade._resolve_download_url_for_aria2(
            url,
            headers,
        )

        def build_transfer_options(target_headers: Dict[str, str]) -> Dict[str, Any]:
            opts: Dict[str, Any] = {
                "dir": facade.os.path.dirname(dest_path),
                "out": filename,
                "continue": "true",
                "max-connection-per-server": "4",
                "split": "4",
                "min-split-size": "1M",
                "allow-overwrite": "true",
                "auto-file-renaming": "false",
                "file-allocation": "none",
                "no-want-digest-header": "true",
                # Redirects were already resolved and validated above. Keeping them
                # disabled prevents sensitive headers from reaching another host.
                "max-redirect": "0",
            }
            proxy_url = facade._resolve_proxy_url(settings)
            if proxy_url:
                opts["all-proxy"] = proxy_url
            # Checksum and check-integrity are deliberately omitted from aria2 options.
            # On Windows, aria2c's single-threaded, unaccelerated software checksum
            # verification blocks download completion and freezes the process at 100%
            # for many minutes on 20+ GB models. Instead, verification is handled
            # asynchronously in the background via hardware-accelerated Python hashlib.
            user_agent = facade._get_header_value(target_headers, "User-Agent")
            referer = facade._get_header_value(target_headers, "Referer")
            if user_agent:
                opts["user-agent"] = user_agent
            if referer:
                opts["referer"] = referer

            header_values = [
                f"{key}: {value}"
                for key, value in target_headers.items()
                if str(key).lower() not in {"user-agent", "referer"}
            ]
            if header_values:
                opts["header"] = header_values
            return opts

        options = build_transfer_options(request_headers)

        def add_aria2_transfer(
            target_url: str = "",
            target_options: Optional[Dict[str, Any]] = None,
            *,
            preserve_progress: bool = False,
        ) -> str:
            eff_url = target_url or aria2_url
            eff_options = target_options if target_options is not None else options

            if download_id in facade.cancelled_downloads:
                raise Aria2Error("Download was cancelled")

            new_gid = facade._aria2_rpc(
                "aria2.addUri",
                [[eff_url], eff_options],
            )
            if not isinstance(new_gid, str) or not new_gid:
                raise Aria2Error("aria2 did not return a download gid")

            with facade.aria2_lock:
                facade.aria2_transfers[download_id] = {
                    "gid": new_gid,
                    "path": dest_path,
                }

            if download_id in facade.cancelled_downloads:
                try:
                    facade._aria2_rpc("aria2.forceRemove", [new_gid])
                except Exception:
                    pass
                raise Aria2Error("Download was cancelled")

            with facade.download_lock:
                progress_dict = facade.download_progress.setdefault(
                    download_id,
                    create_initial_progress(
                        url=url,
                        path=dest_path,
                        filename=filename,
                        directory=facade.os.path.dirname(dest_path),
                        download_backend="aria2",
                        start_time=start_time,
                    ),
                )
                updates: Dict[str, Any] = {
                    "aria2_gid": new_gid,
                    "status": "downloading",
                    "error": None,
                }
                if not preserve_progress:
                    updates.update(
                        {
                            "progress": 0,
                            "downloaded": 0,
                            "total_size": 0,
                            "speed": 0,
                        }
                    )
                progress_dict.update(updates)
            return new_gid

        recovery_attempted = False
        try:
            gid = add_aria2_transfer()
        except Exception as exc:
            if (
                not recovery_attempted
                and download_id not in facade.cancelled_downloads
                and facade._is_aria2_missing_control_file_error(exc)
            ):
                recovery_attempted = True
                facade._set_download_progress_status(
                    download_id,
                    "starting",
                    error=None,
                    speed=0,
                )
                if facade._recover_aria2_missing_control_file(
                    download_id,
                    "",
                    settings,
                ):
                    gid = add_aria2_transfer()
                else:
                    raise
            else:
                raise

        log.info(f"Starting aria2 download: {filename}")
        last_cli_log = start_time

        while True:
            if download_id in facade.cancelled_downloads:
                try:
                    facade._aria2_rpc(
                        "aria2.forceRemove",
                        [gid],
                    )
                except Exception:
                    pass
                with facade.download_lock:
                    if download_id in facade.download_progress:
                        facade.download_progress[download_id]["status"] = "cancelled"
                        facade.download_progress[download_id]["speed"] = 0
                facade._delete_partial_download_files(
                    dest_path,
                )
                facade.cancelled_downloads.discard(download_id)
                result["error"] = "Download cancelled"
                return result

            status = facade._aria2_tell_status(
                gid,
            )
            state = str(status.get("status") or "")
            total_size = facade._parse_aria2_int(status.get("totalLength"))
            downloaded = facade._parse_aria2_int(status.get("completedLength"))
            speed = facade._parse_aria2_int(status.get("downloadSpeed"))
            connections = facade._parse_aria2_int(status.get("connections"))
            progress = int((downloaded / total_size) * 100) if total_size > 0 else 0
            mapped_status = {
                "active": "downloading",
                "waiting": "downloading",
                "paused": "paused",
                "complete": "completed",
                "error": "error",
                "removed": "cancelled",
            }.get(state, state or "downloading")

            with facade.download_lock:
                if download_id in facade.download_progress:
                    facade.download_progress[download_id].update(
                        {
                            "status": mapped_status,
                            "progress": max(0, min(progress, 100)),
                            "total_size": total_size,
                            "downloaded": downloaded,
                            "speed": (
                                0
                                if mapped_status in {"paused", "completed"}
                                else speed
                            ),
                            "connections": connections,
                            "download_backend": "aria2",
                            "aria2_gid": gid,
                        }
                    )

            now = facade.time.time()
            if (
                now - last_cli_log >= facade.CLI_LOG_INTERVAL
                and mapped_status == "downloading"
            ):
                last_cli_log = now
                total_str = facade.format_bytes(total_size) if total_size else "?"
                log.info(
                    "aria2 progress: "
                    f"{facade.format_bytes(downloaded)} / {total_str} "
                    f"({progress}%) - {facade.format_bytes(speed)}/s"
                )

            if state == "complete":
                completed_path = facade._resolve_aria2_completed_path(
                    status,
                    dest_path,
                )
                size = (
                    facade.os.path.getsize(completed_path)
                    if facade.os.path.exists(completed_path)
                    else downloaded
                )
                clean_expected = str(expected_sha256 or "").lower().strip()

                if clean_expected and facade.os.path.isfile(completed_path):
                    with facade.download_lock:
                        if download_id in facade.download_progress:
                            facade.download_progress[download_id].update(
                                {
                                    "status": "verifying",
                                    "progress": 0,
                                    "downloaded": 0,
                                    "total_size": size,
                                    "speed": 0,
                                    "path": completed_path,
                                    "directory": facade.os.path.dirname(completed_path),
                                    "expected_sha256": clean_expected,
                                }
                            )
                    log.info(
                        f"aria2 transfer complete for {filename}; verifying SHA256 integrity..."
                    )

                    verify_fn = getattr(
                        facade,
                        "verify_download_sha256_with_progress",
                        None,
                    ) or verify_download_sha256_with_progress

                    is_match, actual_sha256, is_cancelled = verify_fn(
                        completed_path,
                        clean_expected,
                        download_id=download_id,
                        size=size,
                        dependencies=facade,
                    )

                    if is_cancelled or download_id in facade.cancelled_downloads:
                        facade._delete_partial_download_files(completed_path)
                        facade.cancelled_downloads.discard(download_id)
                        with facade.download_lock:
                            if download_id in facade.download_progress:
                                facade.download_progress[download_id]["status"] = "cancelled"
                                facade.download_progress[download_id]["speed"] = 0
                        result["error"] = "Download cancelled"
                        return result

                    if not is_match:
                        log.error(
                            f"✗ SHA256 mismatch detected for {filename}! "
                            f"Expected {clean_expected}, got {actual_sha256}"
                        )
                        bad_path = f"{completed_path}.badsha"
                        try:
                            facade.os.replace(completed_path, bad_path)
                        except OSError as exc:
                            log.warning(
                                f"Could not preserve SHA256-mismatched download at {bad_path}: {exc}"
                            )
                            bad_path = ""

                        error_msg = f"SHA256 mismatch: expected {clean_expected}, got {actual_sha256}"
                        if bad_path:
                            error_msg += f"; file kept at {bad_path}"
                            sidecar_model_path = (
                                bad_path
                                if facade.os.path.exists(completed_path)
                                else completed_path
                            )
                            try:
                                payload = facade.build_model_resolver_metadata(
                                    sidecar_model_path,
                                    {"sha256": actual_sha256, "size": size},
                                    category,
                                )
                                payload.update(
                                    {
                                        "expected_sha256": clean_expected,
                                        "sha256_verified": False,
                                    }
                                )
                                sidecar_meta_path = (
                                    facade.get_model_resolver_sidecar_path(
                                        sidecar_model_path
                                    )
                                )
                                facade.write_json_atomic(
                                    sidecar_meta_path, payload, indent=2
                                )
                            except Exception as exc:
                                log.warning(
                                    f"Could not save metadata for {bad_path}: {exc}"
                                )

                        with facade.download_lock:
                            if download_id in facade.download_progress:
                                facade.download_progress[download_id].update(
                                    {
                                        "status": "error",
                                        "error": error_msg,
                                        "speed": 0,
                                        "sha256": actual_sha256,
                                        "actual_sha256": actual_sha256,
                                        "expected_sha256": clean_expected,
                                        "sha256_verified": False,
                                        "path": bad_path or completed_path,
                                    }
                                )

                        result.update(
                            {
                                "success": False,
                                "error": error_msg,
                                "path": bad_path or completed_path,
                                "size": size,
                                "sha256": actual_sha256,
                                "expected_sha256": clean_expected,
                                "sha256_verified": False,
                            }
                        )
                        return result

                if not clean_expected:
                    damage = facade.check_safetensors_damage(completed_path)
                    if damage:
                        error_msg = f"Safetensors file is corrupted or truncated ({damage})"
                        log.error(f"✗ Aria2 download rejected: {completed_path} - {error_msg}")
                        with facade.download_lock:
                            if download_id in facade.download_progress:
                                facade.download_progress[download_id].update(
                                    {
                                        "status": "error",
                                        "error": error_msg,
                                        "speed": 0,
                                        "sha256_verified": False,
                                    }
                                )
                        result.update(
                            {
                                "success": False,
                                "error": error_msg,
                                "sha256_verified": False,
                            }
                        )
                        return result

                metadata_path = facade.write_model_resolver_metadata(
                    completed_path,
                    metadata or {},
                    category,
                    url,
                    create_preview=True,
                )
                if metadata_path and facade.os.path.isfile(metadata_path) and clean_expected:
                    meta = facade.read_json_safe(metadata_path, {})
                    if isinstance(meta, dict):
                        meta["sha256_verified"] = True
                        meta["sha256"] = clean_expected
                        facade.write_json_atomic(metadata_path, meta, indent=2)

                with facade.download_lock:
                    facade.download_progress[download_id].update(
                        {
                            "status": "completed",
                            "progress": 100,
                            "downloaded": size,
                            "total_size": total_size or size,
                            "speed": 0,
                            "path": completed_path,
                            "directory": facade.os.path.dirname(completed_path),
                            "sha256_verified": True if clean_expected else None,
                            "sha256": clean_expected or None,
                            "expected_sha256": clean_expected or None,
                        }
                    )
                    if metadata_path:
                        facade.download_progress[download_id][
                            "metadata_path"
                        ] = metadata_path
                result.update(
                    {
                        "success": True,
                        "path": completed_path,
                        "size": size,
                        "metadata_path": metadata_path,
                        "sha256_verified": True if clean_expected else None,
                        "sha256": clean_expected or None,
                    }
                )
                guard_fn = getattr(facade, "get_connectivity_guard", None)
                if callable(guard_fn):
                    guard_fn().record_success(url)
                elapsed = facade.time.time() - start_time
                avg_speed = size / elapsed if elapsed > 0 else 0
                log.info(f"✓ aria2 download complete: {filename}")
                log.info(
                    f"Size: {facade.format_bytes(size)}, Time: {elapsed:.1f}s, "
                    f"Avg speed: {facade.format_bytes(int(avg_speed))}/s"
                )
                facade.invalidate_model_caches()

                return result

            if state == "error":
                error_msg = status.get("errorMessage") or "aria2 download failed"
                if (
                    not recovery_attempted
                    and download_id not in facade.cancelled_downloads
                    and facade._is_aria2_missing_control_file_error(error_msg)
                ):
                    recovery_attempted = True
                    facade._set_download_progress_status(
                        download_id,
                        "starting",
                        error=None,
                        speed=0,
                    )
                    recovered = facade._recover_aria2_missing_control_file(
                        download_id,
                        gid,
                        settings,
                    )
                    if recovered:
                        gid = add_aria2_transfer(
                            aria2_url,
                            options,
                            preserve_progress=True,
                        )
                        continue

                if (
                    url_recovery_attempts < max_url_recovery
                    and download_id not in facade.cancelled_downloads
                    and facade._is_aria2_recoverable_url_error(error_msg)
                ):
                    url_recovery_attempts += 1
                    log.warning(
                        f"aria2 transfer for {filename} failed with '{error_msg}'; "
                        f"refreshing signed URL and resuming partial download "
                        f"(attempt {url_recovery_attempts}/{max_url_recovery})"
                    )
                    try:
                        facade._aria2_rpc("aria2.removeDownloadResult", [gid])
                    except Exception:
                        pass
                    facade.time.sleep(1.0)
                    try:
                        facade._ensure_aria2_daemon(settings)
                        aria2_url, request_headers = (
                            facade._resolve_download_url_for_aria2(
                                url,
                                headers,
                            )
                        )
                        options = build_transfer_options(request_headers)
                        gid = add_aria2_transfer(
                            aria2_url,
                            options,
                            preserve_progress=True,
                        )
                        continue
                    except Exception as refresh_exc:
                        log.warning(
                            f"Could not refresh signed URL for {filename}: {refresh_exc}"
                        )

                if "429" in str(error_msg):
                    coordinator_fn = getattr(facade, "get_rate_limit_coordinator", None)
                    if callable(coordinator_fn):
                        coordinator_fn().register_rate_limit(
                            url,
                            60,
                            reason=f"aria2 download rate limit (HTTP 429) for {filename}",
                        )
                with facade.download_lock:
                    facade.download_progress[download_id]["status"] = "error"
                    facade.download_progress[download_id]["error"] = error_msg
                result["error"] = error_msg
                return result

            if state == "removed":
                with facade.download_lock:
                    facade.download_progress[download_id]["status"] = "cancelled"
                    facade.download_progress[download_id]["speed"] = 0
                facade._delete_partial_download_files(
                    dest_path,
                )
                facade.cancelled_downloads.discard(download_id)
                result["error"] = "Download cancelled"
                return result

            facade.time.sleep(0.5)

    except Exception as exc:
        guard_fn = getattr(facade, "get_connectivity_guard", None)
        if callable(guard_fn):
            guard_fn().record_failure(url, exc)
        if download_id in facade.cancelled_downloads:
            facade._delete_partial_download_files(dest_path)
            facade.cancelled_downloads.discard(download_id)
            result["error"] = "Download cancelled"
            with facade.download_lock:
                if download_id in facade.download_progress:
                    facade.download_progress[download_id]["status"] = "cancelled"
                    facade.download_progress[download_id]["speed"] = 0
            return result
        error_msg = facade._sanitize_download_error(exc)
        with facade.download_lock:
            if download_id in facade.download_progress:
                facade.download_progress[download_id]["status"] = "error"
                facade.download_progress[download_id]["error"] = error_msg
                facade.download_progress[download_id]["speed"] = 0
        result["error"] = error_msg
        log.error(f"✗ aria2 download failed: {filename}")
        log.error(f"Error: {error_msg}")
        return result
    finally:
        with facade.aria2_lock:
            facade.aria2_transfers.pop(download_id, None)
            facade.aria2_action_locks.pop(download_id, None)
            facade.aria2_desired_states.pop(download_id, None)
        facade._schedule_aria2_idle_stop()


def verify_download_sha256_with_progress(
    completed_path: str,
    expected_sha256: str,
    *,
    download_id: str = "",
    size: int = 0,
    dependencies: Any = None,
) -> tuple[bool, str, bool]:
    """Verify downloaded model SHA256 while streaming progress to download_progress.

    Returns (is_match, actual_sha256, is_cancelled).
    """
    facade = require_download_dependencies(dependencies, "aria2 backend")
    clean_expected = str(expected_sha256 or "").lower().strip()
    if not clean_expected or not facade.os.path.isfile(completed_path):
        return True, "", False

    filename = facade.get_filename_from_path(completed_path)
    file_size = (
        size
        or (
            facade.os.path.getsize(completed_path)
            if facade.os.path.isfile(completed_path)
            else 0
        )
    )
    hasher = facade.hashlib.sha256()

    start_t = facade.time.time()
    last_ui_update = start_t
    last_cli_log = start_t
    verified_bytes = 0
    last_verified_bytes = 0

    with open(completed_path, "rb") as file_handle:
        while True:
            if download_id and download_id in facade.cancelled_downloads:
                return False, "", True

            chunk = file_handle.read(4 * 1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
            verified_bytes += len(chunk)

            now = facade.time.time()
            if now - last_ui_update >= 0.25:
                time_delta = now - last_ui_update
                bytes_delta = verified_bytes - last_verified_bytes
                verify_speed = int(bytes_delta / time_delta) if time_delta > 0 else 0
                last_ui_update = now
                last_verified_bytes = verified_bytes
                pct = int((verified_bytes / file_size) * 100) if file_size > 0 else 0

                if download_id:
                    with facade.download_lock:
                        if download_id in facade.download_progress:
                            facade.download_progress[download_id].update(
                                {
                                    "status": "verifying",
                                    "progress": pct,
                                    "downloaded": verified_bytes,
                                    "total_size": file_size,
                                    "speed": verify_speed,
                                }
                            )

            if now - last_cli_log >= facade.CLI_LOG_INTERVAL:
                last_cli_log = now
                pct = int((verified_bytes / file_size) * 100) if file_size > 0 else 0
                log.info(
                    f"Verifying SHA256 for {filename}: "
                    f"{facade.format_bytes(verified_bytes)} / {facade.format_bytes(file_size)} "
                    f"({pct}%)"
                )

    actual_sha256 = hasher.hexdigest().lower()
    return (actual_sha256 == clean_expected), actual_sha256, False


def start_background_sha256_verification(
    completed_path: str,
    expected_sha256: str,
    *,
    download_id: str = "",
    metadata_path: Optional[str] = None,
    dependencies: Any = None,
) -> Optional[Any]:
    """Verify downloaded model SHA256 in a background thread using hardware-accelerated Python hashlib."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    clean_expected = str(expected_sha256 or "").lower().strip()
    if not clean_expected or not facade.os.path.isfile(completed_path):
        return None

    def _worker() -> None:
        filename = facade.get_filename_from_path(completed_path)
        log.debug(f"Starting background SHA256 verification for {filename}...")
        try:
            is_match, actual_sha256, is_cancelled = verify_download_sha256_with_progress(
                completed_path,
                expected_sha256,
                download_id=download_id,
                dependencies=facade,
            )
            if is_cancelled:
                return

            target_meta_path = (
                metadata_path
                or facade.get_model_resolver_sidecar_path(completed_path)
            )
            if is_match:
                log.info(f"✓ Background SHA256 verified for: {filename}")
                if download_id:
                    with facade.download_lock:
                        if download_id in facade.download_progress:
                            facade.download_progress[download_id]["status"] = "completed"
                            facade.download_progress[download_id]["progress"] = 100
                            facade.download_progress[download_id]["speed"] = 0
                            facade.download_progress[download_id]["sha256_verified"] = True
                            facade.download_progress[download_id]["sha256"] = actual_sha256
                if target_meta_path and facade.os.path.isfile(target_meta_path):
                    meta = facade.read_json_safe(target_meta_path, {})
                    if isinstance(meta, dict):
                        meta["sha256_verified"] = True
                        meta["sha256"] = actual_sha256
                        facade.write_json_atomic(target_meta_path, meta, indent=2)
            else:
                log.error(
                    f"✗ SHA256 mismatch detected for {filename}! "
                    f"Expected {clean_expected}, got {actual_sha256}"
                )
                bad_path = f"{completed_path}.badsha"
                try:
                    facade.os.replace(completed_path, bad_path)
                except OSError:
                    bad_path = ""
                error_msg = f"SHA256 mismatch: expected {clean_expected}, got {actual_sha256}"
                if bad_path:
                    error_msg += f"; file kept at {bad_path}"
                if download_id:
                    with facade.download_lock:
                        if download_id in facade.download_progress:
                            facade.download_progress[download_id]["status"] = "error"
                            facade.download_progress[download_id]["sha256_verified"] = False
                            facade.download_progress[download_id]["actual_sha256"] = actual_sha256
                            facade.download_progress[download_id]["error"] = error_msg
                if target_meta_path and facade.os.path.isfile(target_meta_path):
                    meta = facade.read_json_safe(target_meta_path, {})
                    if isinstance(meta, dict):
                        meta["sha256_verified"] = False
                        meta["actual_sha256"] = actual_sha256
                        facade.write_json_atomic(target_meta_path, meta, indent=2)
        except Exception as exc:
            log.warning(f"Background SHA256 verification failed for {filename}: {exc}")

    thread_name = f"mr-verify-sha256-{download_id or facade.get_filename_from_path(completed_path)}"
    thread = facade.threading.Thread(
        target=_worker,
        name=thread_name,
        daemon=True,
    )
    thread.start()
    return thread


def force_remove_aria2_transfer(
    download_id: str,
    gid: str,
    *,
    dependencies: Any = None,
) -> None:
    """Request removal of an active aria2 transfer."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    try:
        facade._aria2_rpc(
            "aria2.forceRemove",
            [gid],
        )
    except Exception as exc:
        log.warning(f"Could not cancel aria2 download {download_id}: {exc}")
        with facade.download_lock:
            if download_id in facade.download_progress:
                facade.download_progress[download_id]["status"] = "cancelled"
                facade.download_progress[download_id]["speed"] = 0
                facade.cancelled_downloads.discard(download_id)


def get_aria2_action_lock(
    download_id: str,
    *,
    dependencies: Any = None,
) -> Any:
    """Return the per-download lock used to serialize aria2 actions."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    with facade.aria2_lock:
        lock = facade.aria2_action_locks.get(download_id)
        if lock is None:
            lock = facade.threading.Lock()
            facade.aria2_action_locks[download_id] = lock
        return lock


def set_download_progress_status(
    download_id: str,
    status: str,
    *,
    dependencies: Any = None,
    **updates: Any,
) -> None:
    """Update a download status while holding the progress lock."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    with facade.download_lock:
        if download_id in facade.download_progress:
            facade.download_progress[download_id]["status"] = status
            facade.download_progress[download_id].update(updates)


def run_aria2_desired_state_worker(
    download_id: str,
    *,
    dependencies: Any = None,
) -> None:
    """Apply the latest queued pause/resume request for a transfer."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    while True:
        with facade.aria2_lock:
            desired = dict(facade.aria2_desired_states.get(download_id) or {})
        if not desired or download_id in facade.cancelled_downloads:
            with facade.aria2_lock:
                state = facade.aria2_desired_states.get(download_id)
                if state:
                    state["running"] = False
            return

        desired_status = str(desired.get("status") or "")
        desired_seq = int(desired.get("seq") or 0)
        transfer = facade.aria2_transfers.get(download_id)
        gid = transfer.get("gid") if isinstance(transfer, dict) else ""
        if not gid:
            with facade.aria2_lock:
                facade.aria2_desired_states.pop(download_id, None)
            return

        method = "aria2.forcePause" if desired_status == "paused" else "aria2.unpause"
        try:
            with facade._get_aria2_action_lock(
                download_id,
            ):
                facade._aria2_rpc(
                    method,
                    [gid],
                )
            current_speed = facade.download_progress.get(download_id, {}).get(
                "speed",
                0,
            )
            facade._set_download_progress_status(
                download_id,
                desired_status,
                speed=0 if desired_status == "paused" else current_speed,
            )
        except Exception as exc:
            if facade._aria2_action_error_is_ok(
                desired_status,
                str(exc),
            ):
                current_speed = facade.download_progress.get(download_id, {}).get(
                    "speed",
                    0,
                )
                facade._set_download_progress_status(
                    download_id,
                    desired_status,
                    speed=0 if desired_status == "paused" else current_speed,
                )
            else:
                if desired_status == "downloading":
                    facade._set_download_progress_status(
                        download_id,
                        "paused",
                        speed=0,
                    )
                safe_error = facade._sanitize_download_error(exc)
                log.warning(
                    f"aria2 {desired_status} action failed for "
                    f"{download_id}: {safe_error}"
                )

        with facade.aria2_lock:
            latest = facade.aria2_desired_states.get(download_id)
            if not latest:
                return
            if int(latest.get("seq") or 0) == desired_seq:
                facade.aria2_desired_states.pop(download_id, None)
                return


def queue_aria2_desired_state(
    download_id: str,
    status: str,
    *,
    dependencies: Any = None,
) -> Dict[str, Any]:
    """Queue an aria2 pause/resume state change and start its worker."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    transfer = facade.aria2_transfers.get(download_id)
    if not transfer or not transfer.get("gid"):
        return {"success": False, "error": "Download action is not available yet"}

    start_worker = False
    with facade.aria2_lock:
        previous = facade.aria2_desired_states.get(download_id) or {}
        seq = int(previous.get("seq") or 0) + 1
        running = bool(previous.get("running"))
        facade.aria2_desired_states[download_id] = {
            "status": status,
            "seq": seq,
            "running": True,
        }
        start_worker = not running

    current_speed = facade.download_progress.get(download_id, {}).get("speed", 0)
    facade._set_download_progress_status(
        download_id,
        status,
        speed=0 if status == "paused" else current_speed,
    )

    if start_worker:
        facade.threading.Thread(
            target=facade._run_aria2_desired_state_worker,
            args=(download_id,),
            daemon=True,
        ).start()

    message = "Download paused" if status == "paused" else "Download resumed"
    return {"success": True, "message": message}


def _set_aria2_desired_download_state(
    download_id: str,
    status: str,
    *,
    dependencies: Any = None,
) -> Dict[str, Any]:
    facade = require_download_dependencies(dependencies, "aria2 backend")
    cancelled = getattr(facade, "cancelled_downloads", None) or set()
    if download_id in cancelled:
        return {"success": False, "error": "Download is being cancelled"}
    queue_fn = getattr(facade, "_queue_aria2_desired_state", None)
    if callable(queue_fn):
        return queue_fn(
            download_id,
            status,
        )
    return {"success": False, "error": "Download action is not available yet"}


def pause_download(download_id: str, *, dependencies: Any = None) -> Dict[str, Any]:
    """Pause an aria2 or Python download."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    cancelled = getattr(facade, "cancelled_downloads", None) or set()
    if download_id in cancelled:
        return {"success": False, "error": "Download is being cancelled"}

    progress_info = getattr(facade, "download_progress", {}).get(download_id) or {}
    status = str(progress_info.get("status") or "").lower()
    if status == "completed":
        return {"success": False, "error": "Download has already completed", "status": "completed"}
    if status == "cancelled":
        return {"success": False, "error": "Download has been cancelled", "status": "cancelled"}
    if status == "paused":
        return {"success": True, "message": "Download paused"}

    is_py_active = getattr(facade, "is_python_download_active", None)
    if callable(is_py_active) and is_py_active(download_id):
        pause_py = getattr(facade, "pause_python_download", None)
        if callable(pause_py):
            pause_py(download_id)
        set_status = getattr(facade, "_set_download_progress_status", None)
        if callable(set_status):
            set_status(download_id, "paused", speed=0)
        update_store = getattr(facade, "update_download_progress_state", None)
        if callable(update_store):
            update_store(download_id, status="paused")
        return {"success": True, "message": "Download paused"}

    return _set_aria2_desired_download_state(
        download_id,
        "paused",
        dependencies=facade,
    )


def resume_download(download_id: str, *, dependencies: Any = None) -> Dict[str, Any]:
    """Resume a paused aria2 or Python download or restart an interrupted download."""
    facade = require_download_dependencies(dependencies, "aria2 backend")
    cancelled = getattr(facade, "cancelled_downloads", None) or set()
    if download_id in cancelled:
        return {"success": False, "error": "Download is being cancelled"}

    progress_info = getattr(facade, "download_progress", {}).get(download_id) or {}
    status = str(progress_info.get("status") or "").lower()
    if status == "completed":
        return {"success": True, "message": "Download is already completed", "status": "completed"}
    if status == "downloading":
        return {"success": True, "message": "Download is already running"}

    is_py_active = getattr(facade, "is_python_download_active", None)
    if callable(is_py_active) and is_py_active(download_id):
        resume_py = getattr(facade, "resume_python_download", None)
        if callable(resume_py):
            resume_py(download_id)
        set_status = getattr(facade, "_set_download_progress_status", None)
        if callable(set_status):
            set_status(download_id, "downloading")
        update_store = getattr(facade, "update_download_progress_state", None)
        if callable(update_store):
            update_store(download_id, status="downloading")
        return {"success": True, "message": "Download resumed"}

    result = _set_aria2_desired_download_state(
        download_id,
        "downloading",
        dependencies=facade,
    )
    if result.get("success"):
        return result

    if result.get("error") == "Download action is not available yet":
        get_spec_fn = getattr(facade, "get_persisted_spec", None)
        if callable(get_spec_fn):
            persisted_spec = get_spec_fn(download_id)
            if persisted_spec and isinstance(persisted_spec, dict):
                start_fn = getattr(facade, "start_background_download", None)
                if callable(start_fn):
                    start_fn(
                        url=persisted_spec.get("url", ""),
                        filename=persisted_spec.get("filename", ""),
                        category=persisted_spec.get("category", ""),
                        headers=persisted_spec.get("headers"),
                        subfolder=persisted_spec.get("subfolder", ""),
                        base_directory=persisted_spec.get("base_directory", ""),
                        metadata=persisted_spec.get("metadata"),
                        download_id=download_id,
                    )
                    return {"success": True, "message": "Download resumed"}

    return result
