"""Render a large, monochrome 320x240 quota card."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .protocol import device_jpeg


WIDTH, HEIGHT = 320, 240
FONT_DIR = Path("/System/Library/Fonts/Supplemental")
LINUX_FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")


def _font(size, bold=False):
    paths = [FONT_DIR / ("Arial Bold.ttf" if bold else "Arial.ttf"),
             LINUX_FONT_DIR / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")]
    for path in paths:
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def _text_right(draw, x, y, value, font, color):
    width = draw.textbbox((0, 0), value, font=font)[2]
    draw.text((x - width, y), value, font=font, fill=color)


def render(snapshot):
    image = Image.new("RGB", (WIDTH, HEIGHT), "#000000")
    draw = ImageDraw.Draw(image)
    for provider, top in (("codex", 4), ("claude", 128)):
        values = snapshot["providers"][provider]
        draw.rounded_rectangle((4, top, 315, top + 107), radius=9,
                               fill="#090909", outline="#353535", width=1)
        draw.text((15, top + 5), provider.upper(), font=_font(19, True), fill="#F4F4F4")
        _text_right(draw, 303, top + 11, "STALE" if values["stale"] else "LEFT",
                    _font(12, True), "#BDBDBD")
        for window, line in (("session", top + 31), ("weekly", top + 70)):
            value = values[window]
            percent = value["remainingPercent"] if value else None
            label = "SESSION" if window == "session" else "WEEKLY"
            draw.text((15, line), label, font=_font(16, True), fill="#D4D4D4")
            shown = "--" if percent is None else f"{percent:.0f}%"
            _text_right(draw, 303, line - 7, shown, _font(24, True),
                        "#F4F4F4" if percent is not None else "#888888")
            x0, x1 = 15, 303
            y0, y1 = line + 23, line + 33
            draw.rounded_rectangle((x0, y0, x1, y1), radius=5, fill="#333333")
            if percent is not None and percent > 0:
                width = max(6, round((x1 - x0 + 1) * percent / 100))
                draw.rounded_rectangle((x0, y0, min(x1, x0 + width - 1), y1),
                                       radius=5, fill="#B8B8B8")
    return image


def render_jpeg(snapshot):
    image = render(snapshot)
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=88, subsampling=0, progressive=False)
    return device_jpeg(buffer.getvalue())
