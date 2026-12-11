"""Preview or upload the latest Codex and Claude quota card."""
import argparse
import json
import os

from .client import request
from .config import state_dir
from .usage import fetch_openusage, normalize_openusage
from .usage_renderer import render, render_jpeg


def _save_latest(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    os.replace(temporary, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preview", "upload"))
    args = parser.parse_args()
    snapshot = normalize_openusage(fetch_openusage())
    directory = state_dir() / "usage-card"
    _save_latest(directory / "latest.json", snapshot)
    image = render(snapshot)
    image.save(directory / "preview.png")
    jpeg = render_jpeg(snapshot)
    (directory / "current.jpg").write_bytes(jpeg)
    output = {"preview": str(directory / "preview.png"), "jpegBytes": len(jpeg),
              "providers": snapshot["providers"]}
    if args.action == "upload":
        output["device"] = request("PUT", "/v1/screensaver/image", jpeg, "image/jpeg")
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
