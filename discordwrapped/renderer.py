import asyncio
from dataclasses import dataclass, field
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import local

from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

from .constants import THEMES

WIDTH, HEIGHT = 1200, 900
FONT_DIR = Path(__file__).parent / "assets" / "fonts"
THREAD = local()


@dataclass
class Page:
    eyebrow: str
    title: str
    hero: str = ""
    subtitle: str = ""
    rows: list = field(default_factory=list)
    bars: list = field(default_factory=list)
    heat: list = field(default_factory=list)
    fallback: str = ""
    hero_fallback: str = ""
    emoji: str = ""
    motif: str = ""

    def text(self):
        parts = [self.eyebrow, self.title, self.hero, self.hero_fallback, self.subtitle, self.fallback]
        parts.extend(f"{label} · {value}" for label, value in self.rows)
        parts.extend(f"{label} · {display}" for label, _, display in self.bars)
        return "\n".join(filter(None, parts))


@lru_cache(maxsize=2)
def font_data(bold):
    path = FONT_DIR / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
    return path.read_bytes() if path.is_file() else None


def font(size, bold=False):
    if not hasattr(THREAD, "load_font"):
        @lru_cache(maxsize=48)
        def load_font(size, bold):
            data = font_data(bold)
            if data:
                return ImageFont.truetype(BytesIO(data), size)
            return ImageFont.load_default(size=size)

        THREAD.load_font = load_font
    return THREAD.load_font(size, bold)


def line(draw, text, x, y, limit, size, color, *, bold=False, minimum=19):
    # Pillow cannot draw some embedded Unicode control characters consistently.
    text = " ".join(str(text).split())
    size = max(size, minimum)
    while size > minimum and draw.textlength(text, font=font(size, bold)) > limit:
        size -= 2
    face = font(size, bold)
    if draw.textlength(text, font=face) > limit:
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if draw.textlength(text[:middle] + "…", font=face) <= limit:
                low = middle
            else:
                high = middle - 1
        text = text[:low] + "…"
    draw.text((x, y), text, fill=color, font=face, anchor="lt")


def sticker(draw, motif, accent, panel, curve):
    draw.rounded_rectangle((803, 220, 1085, 394), 42, fill=curve)
    if motif == "chat":
        draw.rounded_rectangle((833, 244, 990, 318), 26, fill=accent)
        draw.polygon(((856, 310), (856, 334), (882, 314)), fill=accent)
        for x in (873, 907, 941):
            draw.ellipse((x, 274, x + 13, 287), fill=panel)
        draw.rounded_rectangle((935, 326, 1052, 370), 18, fill=panel)
        draw.polygon(((1019, 365), (1039, 365), (1039, 381)), fill=panel)
    elif motif == "games":
        draw.rounded_rectangle((842, 262, 1047, 353), 45, fill=accent)
        for x, y in ((893, 285), (898, 278), (996, 281), (1012, 298)):
            draw.rounded_rectangle((x, y, x + 13, y + 13), 3, fill=panel)
        draw.rectangle((882, 296, 916, 307), fill=panel)
        draw.rectangle((894, 285, 905, 319), fill=panel)
    elif motif == "voice":
        for i, height in enumerate((28, 54, 91, 128, 84, 49, 25)):
            x = 845 + i * 31
            draw.rounded_rectangle((x, 307 - height / 2, x + 13, 307 + height / 2), 7, fill=accent)
    else:
        draw.line((857, 335, 914, 272, 969, 335, 1026, 259), fill=accent, width=13, joint="curve")
        for x, y in ((857, 335), (914, 272), (969, 335), (1026, 259)):
            draw.ellipse((x - 11, y - 11, x + 11, y + 11), fill=accent)
    for x, y in ((786, 258), (1101, 347), (1044, 201)):
        draw.line((x - 7, y, x + 7, y), fill=accent, width=3)
        draw.line((x, y - 7, x, y + 7), fill=accent, width=3)


def render(page, theme="midnight", avatar=None):
    bg, panel, accent, fg, muted = THEMES[theme]
    curve = tuple(round(base * 0.62 + highlight * 0.38) for base, highlight in
                  zip(ImageColor.getrgb(panel), ImageColor.getrgb(accent)))
    image = Image.new("RGB", (WIDTH, HEIGHT), bg)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((53, 55, 1147, 845), 44, fill=panel)
    if page.motif:
        sticker(draw, page.motif, accent, bg, curve)
    else:
        for i in range(5):
            draw.arc((885 - i * 21, -115 + i * 24, 1520 + i * 27, 392 - i * 19),
                     65, 145, fill=curve, width=3)
    draw.rounded_rectangle((90, 95, 155, 103), 4, fill=accent)
    line(draw, page.eyebrow.upper(), 172, 87, 900, 22, muted, bold=True, minimum=14)
    avatar_width = 0
    if avatar:
        try:
            with Image.open(BytesIO(avatar)) as source:
                if max(source.size) <= 1024:
                    portrait = ImageOps.fit(source.convert("RGB"), (110, 110))
                    mask = Image.new("L", portrait.size)
                    ImageDraw.Draw(mask).ellipse((0, 0, 109, 109), fill=255)
                    image.paste(portrait, (987, 142), mask)
                    avatar_width = 130
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    line(draw, page.title, 89, 145, 1000 - avatar_width, 68, fg, bold=True)
    if page.hero:
        hero = page.hero
        if page.hero_fallback:
            face = font(106, True)
            missing = bytes(face.getmask("\U0010ffff"))
            glyphs = hero.replace("\ufe0f", "").replace("\ufe0e", "")
            if "\u200d" in glyphs or any(bytes(face.getmask(symbol)) == missing for symbol in glyphs):
                hero = page.hero_fallback
        line(draw, hero, 89, 238, 680 if page.motif else 1000 - avatar_width, 106, accent, bold=True)
    if page.subtitle:
        line(draw, page.subtitle, 91, 358 if page.hero else 240, 675 if page.motif else 1000, 29, muted)
    y = 425 if page.hero or page.motif else 305 if page.subtitle else 267
    if page.heat:
        days, values = page.heat
        peak = max(1, max((value for row in values for value in row), default=0))
        for day, (label, row) in enumerate(zip(days, values)):
            line(draw, label, 95, y + day * 58 + 13, 140, 21, muted)
            for column, value in enumerate(row):
                x = 245 + column * 35
                draw.rounded_rectangle((x, y + day * 58, x + 28, y + day * 58 + 45),
                                       6, fill=accent if value else bg)
                if value:
                    height = round(38 * (1 - (value / peak) ** 0.5))
                    draw.rounded_rectangle((x + 3, y + day * 58 + 3, x + 25,
                                            y + day * 58 + 4 + height), 3, fill=panel)
        for column in range(0, 24, 3):
            line(draw, f"{column:02}", 245 + column * 35, y + 416, 35, 18, muted, minimum=16)
    if page.bars:
        scale = max((value for _, value, _ in page.bars), default=1) or 1
        for label, value, display in page.bars[:12]:
            line(draw, label, 94, y + 4, 385, 24, fg)
            draw.rounded_rectangle((497, y + 5, 895, y + 23), 8, fill=bg)
            if value:
                draw.rounded_rectangle((497, y + 5, 497 + max(8, round(value / scale * 398)),
                                        y + 23), 8, fill=accent)
            line(draw, display, 914, y + 4, 179, 23, muted)
            y += 38
    if page.rows:
        columns = 2 if len(page.rows) > 5 or page.motif == "chat" else 1
        col_width = 508
        for i, (label, value) in enumerate(page.rows[:12]):
            col = i % columns
            row = i // columns
            left = 91 + col * col_width
            top = y + row * 74
            draw.rounded_rectangle((left, top, left + (485 if columns == 2 else 1014), top + 64),
                                   12, fill=bg)
            label_width = 220 if columns == 2 else 386
            line(draw, label, left + 14, top + 20, label_width, 23, muted)
            line(draw, value, left + label_width + 26, top + 19,
                 435 - label_width if columns == 2 else 580, 25, fg, bold=True)
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


class Renderer:
    def __init__(self):
        self.slots = asyncio.Semaphore(2)

    async def page(self, page, theme, avatar=None):
        async with self.slots:
            loop = asyncio.get_running_loop()
            worker = loop.run_in_executor(None, render, page, theme, avatar)
            try:
                return await asyncio.shield(worker)
            except asyncio.CancelledError:
                await worker
                raise
