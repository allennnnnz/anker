"""Code-only 320x240 agent notification card."""
from io import BytesIO
from functools import lru_cache
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont

from .protocol import device_jpeg
from .usage_renderer import _font


@lru_cache(maxsize=1)
def _system_cjk_font():
    for path in (Path("/System/Library/Fonts/STHeiti Medium.ttc"),
                 Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
                 Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
                 Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc")):
        if path.exists():
            return path
    try:
        result = subprocess.run(["fc-match", "-f", "%{file}", "sans:lang=zh"],
                                capture_output=True, text=True, timeout=2)
        path = Path(result.stdout.strip())
        if result.returncode == 0 and path.is_file():
            return path
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def _content_font(text, size):
    if any(ord(ch) > 0x024f for ch in text):
        path = _system_cjk_font()
        if path is not None:
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                pass
    return _font(size, True)


def _wrap(draw, text, font, width, maximum=5):
    remaining = " ".join(str(text).split())
    lines = []
    while remaining and len(lines) < maximum:
        end = 1
        while end <= len(remaining) and draw.textbbox((0, 0), remaining[:end], font=font)[2] <= width:
            end += 1
        end = max(1, end - 1)
        if end < len(remaining) and " " in remaining[:end]:
            end = remaining[:end].rfind(" ")
        if end < len(remaining) and len(remaining[end:].strip()) <= 3 and end > 7:
            end -= 4
        line = remaining[:end].strip()
        remaining = remaining[end:].strip()
        if len(lines) == maximum - 1 and remaining:
            while line and draw.textbbox((0, 0), line + "…", font=font)[2] > width:
                line = line[:-1]
            line += "…"
        lines.append(line)
    return lines


def render(event, count=1):
    image = Image.new("RGB", (320, 240), "#000000")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((4, 4, 315, 235), radius=10,
                           fill="#090909", outline="#555555", width=2)
    source = event["source"].upper()[:12]
    kind = event["kind"]
    status = "NEEDS YOU" if kind == "needs_action" else "DONE" if kind == "completed" else "NOTICE"
    draw.text((18, 12), source, font=_font(24, True), fill="#F0F0F0")
    status_font = _font(19, True)
    width = draw.textbbox((0, 0), status, font=status_font)[2]
    draw.text((301 - width, 19), status, font=status_font, fill="#B8B8B8")
    draw.line((18, 57, 301, 57), fill="#505050", width=2)
    title = str(event.get("title") or "AGENT")
    font = _content_font(title, 28)
    for index, line in enumerate(_wrap(draw, title, font, 282)):
        draw.text((18, 68 + 32 * index), line, font=font, fill="#E3E3E3")
    return image


def render_jpeg(event, count=1):
    buffer = BytesIO()
    render(event, count).save(buffer, format="JPEG", quality=88, subsampling=0, progressive=False)
    return device_jpeg(buffer.getvalue())
