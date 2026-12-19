"""Refresh existing model metadata through the local panel, without inference."""
import http.cookiejar
import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8768"


def main():
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    opener.open(BASE + "/", timeout=10).close()
    with opener.open(BASE + "/api/state", timeout=30) as response:
        providers = json.load(response).get("providers", [])
    for provider in providers:
        if not provider.get("has_key") or provider.get("needs_account_id") or provider.get("is_local"):
            continue
        payload = json.dumps({"provider": provider["id"], "metadata_only": True}).encode()
        request = urllib.request.Request(BASE + "/api/providers/sync", data=payload, headers={
            "Content-Type": "application/json", "X-Selva-Request": "1",
        })
        try:
            with opener.open(request, timeout=35) as response:
                result = json.load(response)
                print(provider["id"], "updated:", result.get("updated", 0))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            print(provider["id"], "metadata unavailable")


if __name__ == "__main__":
    main()
