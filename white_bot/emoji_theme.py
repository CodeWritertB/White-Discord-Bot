"""Use the server's WHITE emoji pack where available."""

import re

import disnake as d


EMOJI_NAMES = {
    "🤍": "ghost", "🏳": "ghost", "👻": "ghost", "👑": "crown", "🏆": "trophy",
    "⭐": "trophy", "✅": "like", "👍": "like", "⛔": "stop", "❌": "stop",
    "⚠": "shock", "🚫": "stop", "🔎": "think", "❓": "think", "🔍": "think",
    "📨": "headset", "📩": "headset", "🎙": "headset", "🎧": "headset",
    "👥": "wave", "👤": "wave", "🪪": "salute", "🚪": "wave", "🔗": "wave",
    "💬": "wave", "📜": "shield", "🛡": "shield", "🔒": "shield", "🔑": "keys",
    "🛠": "think", "📋": "salute", "📝": "salute", "✏": "salute",
    "📦": "cash", "💰": "cash", "💎": "crown", "🌾": "plant", "🌱": "plant",
    "⚔": "rage", "🎯": "cool", "🔥": "fire", "❄": "snow", "⏳": "sleep",
    "⌛": "sleep", "🕒": "sleep", "📈": "trophy", "📊": "cash",
    "📥": "salute", "↩": "wave", "🔄": "think", "🔁": "wave", "➡": "like",
    "🎉": "party", "🚀": "cool", "🚘": "keys", "🚗": "keys", "📢": "headset",
    "📣": "headset", "📰": "think", "📚": "think", "🏠": "shield",
    "📹": "headset", "🎬": "headset", "🖼": "cool", "👁": "think",
    "➕": "wave", "📂": "cash", "💥": "electric", "🎂": "party", "⚖": "shield",
}
PATTERN = re.compile("|".join(re.escape(symbol) + "\ufe0f?" for symbol in sorted(EMOJI_NAMES, key=len, reverse=True)))


def custom_emoji(guild, symbol):
    name = EMOJI_NAMES.get(symbol.replace("\ufe0f", ""))
    if not name or guild is None:
        return None
    return next((emoji for emoji in guild.emojis
                 if emoji.name.casefold() in (f"white_{name}", name) and emoji.is_usable()), None)


def theme_signature(guild):
    return sorted({str(emoji.id) for symbol in EMOJI_NAMES if (emoji := custom_emoji(guild, symbol))})


def themed_text(guild, value):
    return PATTERN.sub(lambda match: str(custom_emoji(guild, match.group()) or match.group()), value)


def themed_buttons(guild, buttons):
    for button in buttons:
        if isinstance(button, d.ui.Button) and button.emoji and button.emoji.id is None:
            emoji = custom_emoji(guild, button.emoji.name)
            if emoji:
                button.emoji = emoji
    return buttons
