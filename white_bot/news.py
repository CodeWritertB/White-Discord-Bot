"""Translate the configured ROB RUN news feed into White announcements."""

import logging
import os
from html import unescape

import aiohttp
import disnake as d

from .rules import split_text
from .emoji_theme import themed_text
from .storage import lookup


def translation_chunks(text):
    while len(text.encode("utf-8")) > 500:
        prefix = text.encode("utf-8")[:500].decode("utf-8", errors="ignore")
        boundary = max(prefix.rfind("\n"), prefix.rfind(" "))
        size = boundary + 1 if boundary >= len(prefix) // 2 else len(prefix)
        yield text[:size]
        text = text[size:]
    if text:
        yield text


async def translate_free(text):
    translated = []
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        for chunk in translation_chunks(text):
            phrase = chunk.strip()
            if not phrase:
                translated.append(chunk)
                continue
            params = {"q": phrase, "langpair": "en|ru"}
            if email := os.getenv("ROB_RUN_TRANSLATE_EMAIL", "").strip():
                params["de"] = email
            async with session.get("https://api.mymemory.translated.net/get", params=params) as response:
                response.raise_for_status()
                data = await response.json()
            result = (data.get("responseData") or {}).get("translatedText")
            if str(data.get("responseStatus")) != "200" or not isinstance(result, str) or not result.strip():
                raise ValueError("MyMemory не вернул перевод.")
            start = len(chunk) - len(chunk.lstrip())
            translated.append(chunk[:start] + unescape(result.strip()) + chunk[len(chunk.rstrip()):])
    return "".join(translated)


async def translate(text, endpoint):
    if not endpoint:
        return await translate_free(text)
    payload = {"q": text, "source": "auto", "target": "ru", "format": "text"}
    if key := os.getenv("ROB_RUN_TRANSLATE_API_KEY"):
        payload["api_key"] = key
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45)) as session:
        async with session.post(endpoint, json=payload, allow_redirects=False) as response:
            response.raise_for_status()
            result = (await response.json()).get("translatedText")
    if not isinstance(result, str) or not result.strip():
        raise ValueError("Переводчик вернул пустой ответ.")
    return result.strip()


async def relay_news(message):
    snapshots = getattr(message, "message_snapshots", ())
    if not message.webhook_id and not snapshots:
        return
    source = lookup(message.guild, "robRunNews", "channels")
    source_id = str(source.id) if source else os.getenv("ROB_RUN_NEWS_CHANNEL_ID", "").strip()
    if str(message.channel.id) != source_id:
        return
    target = lookup(message.guild, "announcements", "channels")
    if target is None or target.id == message.channel.id:
        logging.warning("Для новостей ROB RUN назначь отдельный канал объявлений.")
        return
    parts = []
    links = []
    for item in snapshots or (message,):
        parts.append(getattr(item, "clean_content", item.content))
        links.extend(attachment.url for attachment in item.attachments)
        for embed in item.embeds:
            parts.extend((embed.title, embed.description))
            for field in embed.fields:
                parts.extend((field.name, field.value))
            links.extend(url for url in (embed.url, embed.image.url, embed.thumbnail.url) if url)
    original = "\n\n".join(part for part in parts if part and part.strip())
    header = themed_text(message.guild, "**📰 ROB RUN · Официальные новости**")
    if original:
        endpoint = os.getenv("ROB_RUN_TRANSLATE_URL", "").strip()
        try:
            original = await translate(original, endpoint)
            header += " · перевод на русский"
        except (aiohttp.ClientError, TimeoutError, ValueError, AttributeError):
            logging.warning("Не удалось перевести новость ROB RUN %s. Публикую оригинал.", message.id)
            header += " · оригинал (перевод недоступен)"
    header += f"\n[Сообщение из ленты]({message.jump_url})"
    content = [header, original, *(f"<{url}>" for url in dict.fromkeys(links))]
    try:
        for chunk in split_text(content, limit=1900):
            await target.send(chunk, allowed_mentions=d.AllowedMentions.none())
    except d.HTTPException:
        logging.exception("Не удалось опубликовать новость ROB RUN %s в объявлениях.", message.id)
    else:
        logging.info("Новость ROB RUN %s опубликована в канале объявлений %s.", message.id, target.id)
