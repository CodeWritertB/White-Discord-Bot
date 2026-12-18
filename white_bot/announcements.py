"""Render and deliver Discord announcements."""

import asyncio
import io
import logging
import re

import disnake as d

from .cards import announcement_card
from .emoji_theme import themed_text
from .rooms import avatar_bytes
from .storage import REVIEWERS, ROLES, get_config, lookup


async def forward_announcement(message):
    if message.author.bot or message.webhook_id or message.type not in (d.MessageType.default, d.MessageType.reply):
        return
    guild = message.guild
    channel = lookup(guild, "announcements", "channels")
    if channel is None or channel.id != message.channel.id:
        return

    mentions = set()

    def role_label(match):
        role = guild.get_role(int(match.group(1)))
        if role:
            mentions.add(f"@{role.name}")
        return "@" + d.utils.escape_markdown(role.name) if role else "@Удалённая роль"

    fallback = "Материалы прикреплены к сообщению в Discord."
    text = re.sub(r"<@&(\d+)>", role_label, message.content) or fallback
    body = message.clean_content or fallback
    author = message.author
    config = get_config(guild)
    names = {role_id: ROLES[key] for key, role_id in config["roles"].items() if key in REVIEWERS}
    roles = sorted(getattr(author, "roles", ()), reverse=True)
    role_name = next((names[str(role.id)] for role in roles if str(role.id) in names), None)
    if role_name is None:
        role_name = next((role.name.rsplit("┃", 1)[-1].strip() for role in roles if not role.is_default()), "Участник")
    avatar = await avatar_bytes(author.display_avatar)
    if avatar is None and author.display_avatar != author.default_avatar:
        avatar = await avatar_bytes(author.default_avatar)
    image = await asyncio.to_thread(announcement_card, body, author.display_name, author.name, role_name, avatar,
                                    mentions=mentions)
    identity = d.utils.escape_markdown(f"{author.display_name} (@{author.name}) · {role_name}")
    header = themed_text(guild, "**📢 Объявление White**") + f" · [Открыть в Discord]({message.jump_url})\nАвтор · {identity}"
    parts = []
    while len(text) > 1500:
        boundary = text.rfind("\n", 0, 1500) + 1
        boundary = boundary or 1500
        parts.append(text[:boundary])
        text = text[boundary:]
    parts.append(text)
    limit = asyncio.Semaphore(5)

    async def deliver(member):
        async with limit:
            try:
                await member.send(f"{header}\n\n{parts[0]}", file=d.File(io.BytesIO(image), "white-announcement.png"),
                                  allowed_mentions=d.AllowedMentions.none())
                for part in parts[1:]:
                    await member.send(part, allowed_mentions=d.AllowedMentions.none())
            except d.Forbidden:
                pass
            except d.HTTPException:
                logging.exception("Не удалось переслать объявление %s участнику %s", message.id, member.id)

    await asyncio.gather(*(deliver(member) for member in guild.members
                           if not member.bot and channel.permissions_for(member).view_channel))
