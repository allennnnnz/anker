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


def _wrap(draw, text, font, width):
    remaining = " ".join(str(text).split())
    lines = []
    while remaining:
        end = 1
        while end <= len(remaining) and draw.textbbox((0, 0), remaining[:end], font=font)[2] <= width:
            end += 1
        end = max(1, end - 1)
        if end < len(remaining):
            space = remaining.rfind(" ", 1, end + 1)
            if space > 0:
                end = space
        line = remaining[:end].strip()
        remaining = remaining[end:].strip()
        lines.append(line)
    return lines


def content_pages(title):
    image = Image.new("RGB", (1, 1))
    draw = ImageDraw.Draw(image)
    title = str(title or "").strip() or "AGENT"
    lines = _wrap(draw, title, _content_font(title, 28), 282)
    return [lines[index:index + 5] for index in range(0, len(lines), 5)]


def render(event, page=0):
    image = Image.new("RGB", (320, 240), "#000000")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((4, 4, 315, 235), radius=10,
                           fill="#090909", outline="#555555", width=2)
    source = event["source"].upper()[:12]
    kind = event["kind"]
    status = "NEEDS YOU" if kind == "needs_action" else "DONE" if kind == "completed" else "NOTICE"
    title = str(event.get("title") or "").strip() or "AGENT"
    pages = content_pages(title)
    page %= len(pages)
    if len(pages) > 1:
        status += f" {page + 1}/{len(pages)}"
    draw.text((18, 12), source, font=_font(24, True), fill="#F0F0F0")
    status_font = _font(19, True)
    width = draw.textbbox((0, 0), status, font=status_font)[2]
    draw.text((301 - width, 19), status, font=status_font, fill="#B8B8B8")
    draw.line((18, 57, 301, 57), fill="#505050", width=2)
    font = _content_font(title, 28)
    for index, line in enumerate(pages[page]):
        draw.text((18, 68 + 32 * index), line, font=font, fill="#E3E3E3")
    return image


def render_jpeg(event, page=0):
    buffer = BytesIO()
    render(event, page).save(buffer, format="JPEG", quality=88, subsampling=0, progressive=False)
    return device_jpeg(buffer.getvalue())
