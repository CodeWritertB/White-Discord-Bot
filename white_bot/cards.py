import re
from io import BytesIO
from math import ceil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .storage import FIELDS
from .emoji_theme import EMOJI_NAMES

ASSETS = Path(__file__).with_name("assets")
FONT = ASSETS / "NotoSans-Regular.ttf"


def paste_round(image, source, position, size, radius):
    badge = ImageOps.fit(source.convert("RGB"), (size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", badge.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    image.paste(badge, position, mask)


def announcement_card(body, display_name, username, role_name, avatar_bytes=None, *, mentions=()):
    font = ImageFont.truetype(str(FONT), 26)
    emoji_font = ImageFont.truetype(str(ASSETS / "NotoEmoji.ttf"), 26)
    title = ImageFont.truetype(str(FONT), 38)
    labels = sorted({label.replace("┃", "|") for label in mentions}, key=len, reverse=True)
    mention_pattern = re.compile("(" + "|".join(map(re.escape, labels)) + ")") if labels else None
    mention_parts = {
        label: [(token, emoji_font if EMOJI.fullmatch(token) else font)
                for token in re.split(f"({EMOJI.pattern})", label) if token]
        for label in labels
    }
    mention_widths = {
        label: 14 + sum(face.getlength(token) for token, face in parts)
        for label, parts in mention_parts.items()
    }

    def token_width(token, face):
        return mention_widths[token] if face is None else face.getlength(token)

    lines = []
    for paragraph in body.replace("┃", "|").split("\n"):
        line = []
        width = 0
        for segment in mention_pattern.split(paragraph) if mention_pattern else (paragraph,):
            if segment in mention_parts:
                line.append((segment, None))
                continue
            for token in re.split(f"({EMOJI.pattern})", segment):
                if EMOJI.fullmatch(token):
                    line.append((token, emoji_font))
                else:
                    line.extend((char, font) for char in token)
        wrapped = []
        for token, face in line:
            length = token_width(token, face)
            if width + length > 800:
                lines.append(wrapped)
                wrapped = []
                width = 0
            wrapped.append((token, face))
            width += length
        lines.append(wrapped)
    if len(lines) > 60:
        lines = [*lines[:59], [("… Продолжение в тексте уведомления", font)]]
    heading = "WHITE · Объявление"
    small = ImageFont.truetype(str(FONT), 21)
    author_parts = [(token, emoji_font if EMOJI.fullmatch(token) else font)
                    for token in re.split(f"({EMOJI.pattern})", " ".join(display_name.split()))]
    details = f"@{username}  ·  {role_name}"
    content_width = max(
        82 + title.getlength(heading),
        121 + max(small.getlength(details), sum(face.getlength(token) for token, face in author_parts)),
        max(sum(token_width(token, face) for token, face in line) for line in lines),
    )
    card_width = min(920, 96 + ceil(content_width))
    right = card_width - 48
    image = Image.new("RGB", (card_width, 292 + 38 * len(lines)), "#111318")
    draw = ImageDraw.Draw(image)
    draw.rectangle((48, 36, 112, 42), fill="#dfbd84")
    with Image.open(ASSETS / "white-logo.png") as logo:
        paste_round(image, logo, (48, 55), 64, 16)
    draw.text((130, 87), heading, font=title, fill="#dfbd84", anchor="lm")
    draw.rounded_rectangle((48, 137, right, 233), radius=22, fill="#1b1e25", outline="#30343d", width=2)
    draw.ellipse((64, 153, 127, 216), fill="#454a58")
    if avatar_bytes:
        try:
            with Image.open(BytesIO(avatar_bytes)) as avatar:
                paste_round(image, avatar, (64, 153), 64, 32)
        except (OSError, ValueError):
            pass
    x = 145
    for token, face in author_parts:
        while token and x + face.getlength(token) > right - 24:
            token = token[:-1] if face is font else ""
        color = "#ff9850" if token.startswith("🔥") else "#85dafa" if token.startswith("❄") else "#f3f4f6"
        draw.text((x, 178), token, font=face, fill=color, anchor="ls")
        x += face.getlength(token)
    if small.getlength(details) > right - 169:
        while small.getlength(details + "…") > right - 169:
            details = details[:-1]
        details += "…"
    draw.text((145, 198), details, font=small, fill="#c7cbd2", anchor="lm")
    for index, line in enumerate(lines):
        x = 48
        baseline = 277 + index * 38
        for token, face in line:
            length = token_width(token, face)
            if face is None:
                draw.rounded_rectangle((x, baseline - 26, x + length, baseline + 6), radius=5, fill="#292e55")
                offset = x + 7
                for part, part_font in mention_parts[token]:
                    color = "#ffad69" if part in ("📣", "📢") else "#b8c2ff"
                    draw.text((offset, baseline), part, font=part_font, fill=color, anchor="ls")
                    offset += part_font.getlength(part)
            else:
                draw.text((x, baseline), token, font=face, fill="#f3f4f6", anchor="ls")
            x += length
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def application_card(number, username, data, display_name=None, avatar_bytes=None):
    regular = ImageFont.truetype(str(FONT), 29)
    label_font = ImageFont.truetype(str(FONT), 24)
    title = ImageFont.truetype(str(FONT), 38)
    margin, gap, tile = 42, 16, 268
    width = 2 * margin + 3 * tile + 2 * gap
    rows = []
    short_labels = {"hours": "Часы в ROB RUN", "activity": "Онлайн в день", "specialty": "Режим игры"}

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
        labels = wrap(short_labels.get(key, label), label_font, tile_width - 110)
        values = wrap(data.get(key) or "—", regular, tile_width - 44)
        rows.append((key, emoji, labels, values, tile_width))
    heights = [max(218, *(84 + 28 * len(labels) + 36 * len(values)
                          for _, _, labels, values, _ in rows[start:start + 3])) for start in (0, 3)]
    heights.extend(max(144, 96 + 36 * len(values)) for _, _, _, values, _ in rows[6:])
    image = Image.new("RGB", (width, 260 + sum(heights) + 3 * gap + margin), "#111318")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((48, 42, 100, 47), radius=2, fill="#c4a675")
    with Image.open(ASSETS / "white-logo.png") as logo:
        paste_round(image, logo, (42, 59), 64, 16)
    draw.text((122, 91), "WHITE", font=title, fill="#f2f3f6", anchor="lm")
    draw.text((width - 48, 91), f"Заявка №{number}", font=label_font, fill="#dfbd84", anchor="rm")
    draw.rounded_rectangle((42, 140, width - 42, 239), 26, fill="#1b1e25", outline="#30343d", width=2)
    draw.ellipse((62, 158, 125, 221), fill="#454a58")
    if avatar_bytes:
        try:
            with Image.open(BytesIO(avatar_bytes)) as source:
                avatar = ImageOps.fit(source.convert("RGB"), (64, 64))
            mask = Image.new("L", (64, 64))
            ImageDraw.Draw(mask).ellipse((0, 0, 63, 63), fill=255)
            image.paste(avatar, (62, 158), mask)
        except (OSError, ValueError):
            pass
    profile = display_name or username
    emoji_font = ImageFont.truetype(str(ASSETS / "NotoEmoji.ttf"), 26)
    x = 144
    for token in re.split(f"({EMOJI.pattern})", profile):
        face = emoji_font if EMOJI.fullmatch(token) else regular
        while token and x + face.getlength(token) > 840:
            token = token[:-1] if face is regular else ""
        color = "#ff9850" if token.startswith("🔥") else "#85dafa" if token.startswith("❄") else "#f2f3f6"
        draw.text((x, 185), token, font=face, fill=color, anchor="ls")
        x += face.getlength(token)
    draw.text((144, 191), "@" + username if username else "Логин недоступен", font=label_font, fill="#c7cbd2")
    y = 260
    for group, height in zip((rows[:3], rows[3:6], rows[6:7], rows[7:]), heights):
        for col, (key, emoji, labels, values, tile_width) in enumerate(group):
            x = margin + col * (tile + gap)
            draw.rounded_rectangle((x, y, x + tile_width, y + height), radius=24,
                                   fill="#1b1e25", outline="#30343d", width=2)
            label_x = x + (84 + tile_width - 22) / 2
            icon_x = x + 22
            if tile_width > tile:
                label_x = x + tile_width / 2 + 34
                icon_x = round(label_x - max(label_font.getlength(line) for line in labels) / 2 - 68)
            draw.rounded_rectangle((icon_x, y + 22, icon_x + 54, y + 76), radius=15, fill="#292720")
            asset = ASSETS / "white-emoji" / f"white_{EMOJI_NAMES.get(emoji, '')}.png"
            if not asset.is_file():
                asset = ASSETS / "application-emoji" / f"{ord(emoji):x}.png"
            with Image.open(asset) as icon:
                badge = icon.convert("RGBA").resize((30, 30), Image.Resampling.LANCZOS)
                image.paste(badge, (icon_x + 12, y + 34), badge)
            label_center = max(49, 25 + 14 * (len(labels) - 1))
            for line_index, line in enumerate(labels):
                draw.text((label_x, y + label_center + (line_index - (len(labels) - 1) / 2) * 28),
                          line, font=label_font, fill="#dfbd84", anchor="mm")
            value_top = y + max(84, label_center + 14 * len(labels) + 10)
            value_y = (value_top + y + height - 12 - (len(values) - 1) * 36) / 2
            modes = (re.findall(r"\bPv[PE]\b", data.get("specialty") or "", re.IGNORECASE)
                     if key == "specialty" else [])
            if modes:
                modes = list(dict.fromkeys(mode[:2].capitalize() + mode[-1].upper() for mode in modes))
                for index, mode in enumerate(modes):
                    center = x + tile_width / 2 + (index - (len(modes) - 1) / 2) * 87
                    background, foreground = ("#4b2734", "#ffa0b2") if mode == "PvP" else ("#203e36", "#9be9bd")
                    draw.rounded_rectangle((center - 39, value_y - 20, center + 39, value_y + 20), 14, fill=background)
                    draw.text((center, value_y), mode, font=regular, fill=foreground, anchor="mm")
                continue
            for line_index, line in enumerate(values):
                draw.text((x + tile_width / 2, value_y + line_index * 36), line,
                          font=regular, fill="#f2f3f6", anchor="mm")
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
