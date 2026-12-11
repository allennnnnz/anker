"""Read CodexBar CLI's quota JSON on Linux."""
import json
import subprocess

from .usage import PROVIDERS, WINDOWS


def fetch_codexbar(timeout=45):
    command = ["codexbar", "--json-only", "--format", "json", "--provider", "both"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=True)
    return json.loads(result.stdout)


def _window(value):
    if not isinstance(value, dict):
        return None
    used = value.get("usedPercent")
    if isinstance(used, bool) or not isinstance(used, (int, float)) or not 0 <= used <= 100:
        return None
    reset = value.get("resetsAt")
    return {"remainingPercent": 100 - used,
            "resetsAt": reset if isinstance(reset, str) else None}


def normalize_codexbar(data):
    if isinstance(data, dict):
        if "provider" in data:
            records = [data]
        else:
            records = data.get("providers", data.get("results"))
    else:
        records = data
    if not isinstance(records, list):
        raise ValueError("Unrecognized CodexBar JSON")
    result = {"schema": "anker.usage-card.v1", "providers": {}}
    for provider in PROVIDERS:
        matches = [item for item in records if isinstance(item, dict) and item.get("provider") == provider]
        if len(matches) != 1:
            raise ValueError(f"CodexBar must return exactly one {provider} account")
        record = matches[0]
        usage = record.get("usage")
        if record.get("error") or not isinstance(usage, dict):
            raise ValueError(f"CodexBar has no usable {provider} quota")
        entry = {"fetchedAt": usage.get("updatedAt"), "stale": False}
        windows = {}
        for item in (usage.get("primary"), usage.get("secondary"), usage.get("tertiary")):
            if not isinstance(item, dict):
                continue
            cadence = item.get("windowMinutes")
            window = "session" if cadence == 300 else "weekly" if cadence == 10080 else None
            if window is not None:
                if window in windows:
                    raise ValueError(f"CodexBar returned duplicate {provider} {window} window")
                windows[window] = _window(item)
        if any(windows.get(window) is None for window in WINDOWS):
            raise ValueError(f"CodexBar lacks a verified session or weekly window for {provider}")
        entry.update(windows)
        result["providers"][provider] = entry
    return result
