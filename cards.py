import re
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from storage import FIELDS

ASSETS = Path(__file__).with_name("assets")
FONT = ASSETS / "NotoSans-Regular.ttf"


def announcement_card(body):
    font = ImageFont.truetype(str(FONT), 26)
    emoji_font = ImageFont.truetype(str(ASSETS / "NotoEmoji.ttf"), 26)
    title = ImageFont.truetype(str(FONT), 38)
    lines = []
    for paragraph in body.replace("┃", "|").split("\n"):
        line = []
        width = 0
        offset = 0
        for match in EMOJI.finditer(paragraph):
            line.extend((char, font) for char in paragraph[offset:match.start()])
            line.append((match.group(), emoji_font))
            offset = match.end()
        line.extend((char, font) for char in paragraph[offset:])
        wrapped = []
        for token, face in line:
            length = face.getlength(token)
            if width + length > 800:
                lines.append(wrapped)
                wrapped = []
                width = 0
            wrapped.append((token, face))
            width += length
        lines.append(wrapped)
    if len(lines) > 60:
        lines = [*lines[:59], [("… Продолжение в тексте уведомления", font)]]
    image = Image.new("RGB", (920, 160 + 38 * len(lines)), "#111318")
    draw = ImageDraw.Draw(image)
    draw.rectangle((48, 36, 112, 42), fill="#dfbd84")
    draw.text((48, 59), "WHITE · Объявление", font=title, fill="#dfbd84")
    for index, line in enumerate(lines):
        x = 48
        for token, face in line:
            draw.text((x, 145 + index * 38), token, font=face, fill="#f3f4f6", anchor="ls")
            x += face.getlength(token)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def application_card(number, username, data, display_name=None, avatar_bytes=None):
    regular = ImageFont.truetype(str(FONT), 23)
    label_font = ImageFont.truetype(str(FONT), 20)
    title = ImageFont.truetype(str(FONT), 38)
    margin, gap, tile = 42, 16, 268
    width = 2 * margin + 3 * tile + 2 * gap
    rows = []

    def wrap(value, font, max_width):
        lines, line = [], ""
        for word in value.split():
            candidate = f"{line} {word}" if line else word
            if line and font.getlength(candidate) > max_width:
                lines.append(line)
                candidate = word
            line = ""
            for char in candidate:
                if font.getlength(line + char) > max_width:
                    lines.append(line.rstrip())
                    line = ""
                line += char
        return [*lines, line]

    for index, (key, (label, _, emoji)) in enumerate(FIELDS.items()):
        tile_width = tile if index < 6 else width - 2 * margin
        labels = wrap(label, label_font, tile_width - 44)
        values = wrap(data.get(key) or "—", regular, tile_width - 44)
        rows.append((emoji, labels, values, tile_width))
    heights = [max(tile, *(116 + 26 * len(labels) + 32 * len(values)
                          for _, labels, values, _ in rows[start:start + 3])) for start in (0, 3)]
    heights.extend(112 + 26 * len(labels) + 32 * len(values) for _, labels, values, _ in rows[6:])
    image = Image.new("RGB", (width, 228 + sum(heights) + 3 * gap + margin), "#111318")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((48, 42, 100, 47), radius=2, fill="#c4a675")
    draw.text((48, 57), "WHITE", font=title, fill="#f2f3f6")
    draw.text((width - 48, 76), f"Заявка №{number}", font=label_font, fill="#dfbd84", anchor="rm")
    draw.rounded_rectangle((42, 140, width - 42, 207), 22, fill="#1b1e25", outline="#30343d", width=2)
    draw.ellipse((58, 155, 99, 196), fill="#454a58")
    if avatar_bytes:
        try:
            with Image.open(BytesIO(avatar_bytes)) as source:
                avatar = ImageOps.fit(source.convert("RGB"), (42, 42))
            mask = Image.new("L", (42, 42))
            ImageDraw.Draw(mask).ellipse((0, 0, 41, 41), fill=255)
            image.paste(avatar, (58, 155), mask)
        except (OSError, ValueError):
            pass
    profile = display_name or username
    emoji_font = ImageFont.truetype(str(ASSETS / "NotoEmoji.ttf"), 23)
    x = 110
    for token in re.split(f"({EMOJI.pattern})", profile):
        face = emoji_font if EMOJI.fullmatch(token) else regular
        while token and x + face.getlength(token) > 840:
            token = token[:-1] if face is regular else ""
        draw.text((x, 173), token, font=face, fill="#f2f3f6", anchor="ls")
        x += face.getlength(token)
    draw.text((110, 177), "@" + username if username else "Логин недоступен", font=label_font, fill="#c7cbd2")
    y = 228
    for group, height in zip((rows[:3], rows[3:6], rows[6:7], rows[7:]), heights):
        for col, (emoji, labels, values, tile_width) in enumerate(group):
            x = margin + col * (tile + gap)
            draw.rounded_rectangle((x, y, x + tile_width, y + height), radius=24,
                                   fill="#1b1e25", outline="#30343d", width=2)
            draw.rounded_rectangle((x + 22, y + 22, x + 76, y + 76), radius=15, fill="#292720")
            asset = ASSETS / "application-emoji" / f"{ord(emoji):x}.png"
            with Image.open(asset) as icon:
                badge = icon.convert("RGBA").resize((30, 30), Image.Resampling.LANCZOS)
                image.paste(badge, (x + 34, y + 34), badge)
            for line_index, line in enumerate(labels):
                draw.text((x + 22, y + 92 + line_index * 26), line, font=label_font, fill="#dfbd84")
            value_y = y + 104 + len(labels) * 26
            for line_index, line in enumerate(values):
                draw.text((x + 22, value_y + line_index * 32), line, font=regular, fill="#f2f3f6")
        y += height + gap
    result = BytesIO()
    image.save(result, format="PNG")
    result.seek(0)
    return result

EMOJI = re.compile(
    r"[\U0001f1e6-\U0001f1ff]{2}|[0-9#*]\ufe0f?\u20e3|"
    r"[\U0001f300-\U0001faff\u2600-\u27bf](?:\ufe0f|[\U0001f3fb-\U0001f3ff])*"
    r"(?:\u200d[\U0001f300-\U0001faff\u2600-\u27bf](?:\ufe0f|[\U0001f3fb-\U0001f3ff])*)*"
)


def room_card(guild, room, owner, locked, hidden, server_icon=None, owner_avatar=None, video_enabled=True):
    image = Image.new("RGB", (640, 430), "#111318")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 640, 6), fill="#c4a675")

    def text(value, xy, size=25, fill="#f2f3f6", width=580):
        font = ImageFont.truetype(str(FONT), size)
        emoji_font = ImageFont.truetype(str(ASSETS / "NotoEmoji.ttf"), size)
        value = " ".join(value.split())
        parts = []
        offset = 0
        for match in EMOJI.finditer(value):
            if match.start() > offset:
                parts.append((value[offset:match.start()], font, None))
            token = match.group()
            code = "-".join(f"{ord(char):x}" for char in token if char != "\ufe0f")
            icon = ASSETS / "application-emoji" / f"{code}.png"
            parts.append((token, emoji_font, icon if icon.is_file() else None))
            offset = match.end()
        if offset < len(value):
            parts.append((value[offset:], font, None))
        x, y = xy
        end = x + width
        lengths = [size + 4 if icon else face.getlength(segment) for segment, face, icon in parts]
        truncated = sum(lengths) > width
        if truncated:
            end -= font.getlength("…")
        for (segment, face, icon), length in zip(parts, lengths):
            if x + length > end:
                if face is font:
                    while segment and x + font.getlength(segment) > end:
                        segment = segment[:-1]
                    draw.text((x, y + size), segment.rstrip(), font=font, fill=fill, anchor="ls")
                    x += font.getlength(segment.rstrip())
                break
            if icon:
                with Image.open(icon) as file:
                    badge = file.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
                    image.paste(badge, (round(x), y + 3), badge)
            else:
                draw.text((x, y + size), segment, font=face, fill=fill, anchor="ls")
            x += length
        if truncated:
            draw.text((x, y + size), "…", font=font, fill=fill, anchor="ls")

    def avatar(data, x, y, size, name):
        mask = Image.new("L", (size, size))
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        if data:
            try:
                with Image.open(BytesIO(data)) as source:
                    picture = ImageOps.fit(source.convert("RGB"), (size, size))
                image.paste(picture, (x, y), mask)
                return
            except (OSError, ValueError):
                pass
        draw.ellipse((x, y, x + size - 1, y + size - 1), fill="#272b35")
        initials = next((char.upper() for char in name if char.isalnum()), "?")
        face = ImageFont.truetype(str(FONT), size // 2)
        draw.text((x + size / 2, y + size / 2), initials, font=face, fill="#dfbd84", anchor="mm")

    avatar(server_icon, 24, 27, 58, guild)
    text(guild, (96, 29), 20, "#c7cbd2", 510)
    text(room.name, (96, 55), 31, width=510)
    draw.line((24, 106, 616, 106), fill="#343843")
    avatar(owner_avatar, 24, 123, 72, owner.display_name)
    text("ВЛАДЕЛЕЦ", (113, 125), 17, "#c4a675", 490)
    text(owner.display_name, (113, 151), 30, width=490)
    fields = (
        ("ВИДИМОСТЬ", "Скрыта" if hidden else "Видна"),
        ("ВХОД", "Закрыт" if locked else "Открыт"),
        ("ЛИМИТ", str(room.user_limit) if room.user_limit else "Без лимита"),
    )
    for index, (title, value) in enumerate(fields):
        x = 24 + index * 200
        draw.rounded_rectangle((x, 226, x + 192, 332), 12, fill="#1b1e25")
        text(title, (x + 12, 242), 17, "#c4a675", 170)
        text(value, (x + 12, 280), 23, width=170)
    text("📹 Видео и демонстрация: " + ("включены" if video_enabled else "выключены"), (24, 350), 20)
    result = BytesIO()
    image.save(result, "PNG")
    result.seek(0)
    return result
