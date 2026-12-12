"""Secret storage for Selva API with multi-key rotation pool support.

Uses macOS Keychain on Darwin and falls back to an owner-only (0600) local
keystore on Linux/Windows/containers so secrets never appear in argv, logs, or
the public catalog.
"""
import json
import os
import re
import secrets
import subprocess
import threading
import time
import sys
import tempfile
from pathlib import Path

SERVICE = "com.svgvisual.selva-api"


def _is_darwin() -> bool:
    return sys.platform == "darwin"


def _store_path() -> Path:
    base = os.environ.get("SELVA_DATA_DIR")
    if base:
        return Path(base) / "secrets.json"
    return Path.home() / ".config" / "svgvisual" / "selva" / "secrets.json"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _account(provider: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", provider or ""))


def _read_file_store() -> dict:
    path = _store_path()
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_file_store(data: dict) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, temp = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _valid_secret(secret: str) -> bool:
    return isinstance(secret, str) and bool(secret.strip()) and not any(c in secret for c in "\r\n\0")


def _mask(secret: str) -> str:
    if len(secret) > 12:
        return secret[:4] + "…" + secret[-4:]
    return "••••"


def _raw_put(account: str, secret: str) -> None:
    if not _account(account):
        raise ValueError("invalid provider id")
    if not secret or any(c in secret for c in "\r\n\0"):
        raise ValueError("invalid secret")
    if _is_darwin():
        script = (
            f'add-generic-password -U -s {SERVICE} -a {account} -w "{_escape(secret)}"\n'
        )
        result = subprocess.run(["security", "-i"], input=script, text=True,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, check=False)
        if result.returncode != 0:
            raise RuntimeError("keychain write failed")
        _invalidate()
        return
    data = _read_file_store()
    data[account] = secret
    _write_file_store(data)
    _invalidate()


_CACHE_TTL = 120.0
_raw_cache: dict[str, tuple[float, str | None]] = {}
_cache_lock = threading.Lock()


def _cache_clear() -> None:
    with _cache_lock:
        _raw_cache.clear()
        globals().get("_keys_cache", {}).clear()


def _raw_get(account: str) -> str | None:
    if not _account(account):
        return None
    now = time.monotonic()
    with _cache_lock:
        hit = _raw_cache.get(account)
        if hit and now - hit[0] < _CACHE_TTL:
            return hit[1]
    if _is_darwin():
        result = subprocess.run(
            ["security", "find-generic-password", "-s", SERVICE, "-a", account, "-w"],
            capture_output=True, text=True, check=False)
        value = result.stdout.rstrip("\n") if result.returncode == 0 else None
        value = value or None
    else:
        stored = _read_file_store().get(account)
        value = stored if isinstance(stored, str) and stored else None
    with _cache_lock:
        _raw_cache[account] = (now, value)
    return value


def _raw_delete(account: str) -> None:
    if not _account(account):
        return
    if _is_darwin():
        subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", account],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        _invalidate()
        return
    data = _read_file_store()
    if account in data:
        data.pop(account, None)
        _write_file_store(data)


def put(provider: str, secret: str) -> None:
    """Set primary API key for a provider (preserving backup keys if any)."""
    _raw_put(provider, secret)


def get(provider: str) -> str | None:
    """Return primary API key (or first key in pool if primary absent)."""
    primary = _raw_get(provider)
    if primary:
        return primary
    backups = _get_backup_list(provider)
    return backups[0] if backups else None


def _backup_account(provider: str) -> str:
    base = provider[:55]
    return f"{base}.backups"


def _get_backup_list(provider: str) -> list[str]:
    if not _account(provider):
        return []
    raw = _raw_get(_backup_account(provider))
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, str) and x]
    except ValueError:
        pass
    return []


def _save_backup_list(provider: str, backups: list[str]) -> None:
    acc = _backup_account(provider)
    if not backups:
        _raw_delete(acc)
        return
    _raw_put(acc, json.dumps(backups, ensure_ascii=False))


_keys_cache: dict[str, tuple[float, list[str]]] = {}


def cache_clear() -> None:
    """Public invalidation hook used after catalog or key edits."""
    _cache_clear()
    with _cache_lock:
        _keys_cache.clear()


def _invalidate(provider: str | None = None) -> None:
    """Drop cached reads after a write so the next call sees fresh state."""
    _cache_clear()
    with _cache_lock:
        if provider is None:
            _keys_cache.clear()
        else:
            _keys_cache.pop(provider, None)


def get_keys(provider: str) -> list[str]:
    """Return deduplicated list of all configured API keys (primary + backups)."""
    if not _account(provider):
        return []
    now = time.monotonic()
    with _cache_lock:
        hit = _keys_cache.get(provider)
        if hit and now - hit[0] < _CACHE_TTL:
            return list(hit[1])
    keys = []
    primary = _raw_get(provider)
    if primary:
        keys.append(primary)
    for item in _get_backup_list(provider):
        if item not in keys:
            keys.append(item)
    with _cache_lock:
        _keys_cache[provider] = (now, list(keys))
    return keys


def add_key(provider: str, secret: str) -> int:
    """Add a primary or backup key without overwriting existing keys. Returns pool size."""
    if not _account(provider):
        raise ValueError("invalid provider id")
    cleaned = secret.strip() if isinstance(secret, str) else ""
    if not _valid_secret(cleaned):
        raise ValueError("invalid secret")
    primary = _raw_get(provider)
    if not primary:
        _raw_put(provider, cleaned)
        _invalidate(provider)
        return len(get_keys(provider))
    if primary == cleaned:
        return len(get_keys(provider))
    backups = _get_backup_list(provider)
    if cleaned not in backups:
        backups.append(cleaned)
        _save_backup_list(provider, backups)
    _invalidate(provider)
    return len(get_keys(provider))


def remove_key_at(provider: str, index: int) -> int:
    """Remove key at 0-based index from the provider pool, promoting next backup if needed."""
    keys = get_keys(provider)
    if not isinstance(index, int) or index < 0 or index >= len(keys):
        return len(keys)
    keys.pop(index)
    if not keys:
        delete(provider)
        return 0
    _raw_put(provider, keys[0])
    _save_backup_list(provider, keys[1:])
    _invalidate(provider)
    return len(keys)


def key_hints(provider: str) -> list[dict]:
    """Return non-secret masked hints for UI display."""
    return [{"index": i, "hint": _mask(k), "primary": i == 0} for i, k in enumerate(get_keys(provider))]


def delete(provider: str) -> None:
    _raw_delete(provider)
    _raw_delete(_backup_account(provider))
    _invalidate(provider)


def backend_name() -> str:
    return "Llavero de macOS" if _is_darwin() else "Almacén local cifrado (0600)"


def ensure_gateway_token() -> str:
    """Return the local inference token, creating it once."""
    token = get("gateway-token")
    if token:
        return token
    token = "sk-selva-" + secrets.token_urlsafe(24)
    put("gateway-token", token)
    return token
