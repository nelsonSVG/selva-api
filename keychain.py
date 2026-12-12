"""macOS Keychain storage for Selva API. Secrets never appear in argv or logs."""
import subprocess

SERVICE = "com.svgvisual.selva-api"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _account(provider: str) -> bool:
    import re
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", provider or ""))


def put(provider: str, secret: str) -> None:
    if not _account(provider):
        raise ValueError("invalid provider id")
    if not secret or any(c in secret for c in "\r\n\0"):
        raise ValueError("invalid secret")
    # The secret travels on stdin to an interactive security session, never argv.
    script = (
        f'add-generic-password -U -s {SERVICE} -a {provider} -w "{_escape(secret)}"\n'
    )
    result = subprocess.run(["security", "-i"], input=script, text=True,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, check=False)
    if result.returncode != 0:
        raise RuntimeError("keychain write failed")


def get(provider: str) -> str | None:
    if not _account(provider):
        return None
    result = subprocess.run(
        ["security", "find-generic-password", "-s", SERVICE, "-a", provider, "-w"],
        capture_output=True, text=True, check=False)
    if result.returncode != 0:
        return None
    return result.stdout.rstrip("\n") or None


def delete(provider: str) -> None:
    if not _account(provider):
        return
    subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", provider],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def ensure_gateway_token() -> str:
    """Return the local inference token, creating it once."""
    token = get("gateway-token")
    if token:
        return token
    import secrets
    token = secrets.token_urlsafe(32)
    put("gateway-token", token)
    return token
