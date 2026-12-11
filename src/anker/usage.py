"""Read only the four quota windows needed for the A210C card."""
from datetime import datetime, timezone
import json
import urllib.request


OPENUSAGE_URL = "http://127.0.0.1:6736/v1/limits"
PROVIDERS = ("codex", "claude")
WINDOWS = ("session", "weekly")


def fetch_openusage(timeout=4):
    request = urllib.request.Request(OPENUSAGE_URL, headers={"Accept": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        if response.headers.get_content_type() != "application/json":
            raise ValueError("OpenUsage did not return JSON")
        return json.load(response)


def _account(accounts, provider):
    matches = [value for key, value in accounts.items()
               if key == provider or key.startswith(provider + "@")]
    if len(matches) > 1:
        raise ValueError(f"OpenUsage has multiple {provider} accounts; select one before displaying usage")
    return matches[0] if matches else None


def _window(resource):
    if not isinstance(resource, dict) or resource.get("kind") != "consumption" or resource.get("unit") != "percent":
        return None
    value = resource.get("used")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
        return None
    remaining = resource.get("remaining")
    if isinstance(remaining, bool) or not isinstance(remaining, (int, float)) or not 0 <= remaining <= 100:
        remaining = 100 - value
    reset = resource.get("resetsAt")
    return {"remainingPercent": remaining, "resetsAt": reset if isinstance(reset, str) else None}


def normalize_openusage(data, now=None):
    if not isinstance(data, dict) or not str(data.get("schema", "")).startswith("openusage.limits.v"):
        raise ValueError("Unrecognized OpenUsage limits schema")
    accounts = data.get("providers")
    if not isinstance(accounts, dict):
        raise ValueError("OpenUsage providers are missing")
    now = now or datetime.now(timezone.utc)
    result = {"schema": "anker.usage-card.v1", "providers": {}}
    for provider in PROVIDERS:
        account = _account(accounts, provider)
        if not isinstance(account, dict):
            result["providers"][provider] = {"fetchedAt": None, "stale": True,
                                               "session": None, "weekly": None}
            continue
        expires = account.get("expiresAt")
        stale = account.get("stale") is True
        if isinstance(expires, str):
            try:
                stale |= datetime.fromisoformat(expires.replace("Z", "+00:00")) <= now
            except ValueError:
                stale = True
        resources = account.get("resources") or {}
        if not isinstance(resources, dict):
            resources = {}
        entry = {"fetchedAt": account.get("fetchedAt"), "stale": stale}
        for window in WINDOWS:
            entry[window] = _window(resources.get(window))
        result["providers"][provider] = entry
    return result
