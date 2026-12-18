import asyncio
import io
import logging
import os
import time

import disnake as d
from disnake.ext import commands, tasks

from . import activity, recruitment, rooms, rules, server, streaks, wipe_server
from .admin_panel import AdminPanel, status_embed
from .announcements import forward_announcement
from .log_format import configure_console, describe_error
from .news import relay_news
from .emoji_theme import theme_signature, themed_text
from .recruitment import respond
from .storage import CLAN, HIGH_STAFF, LEVELS, POSTS, REVIEWERS, VOICE_XP_PER_MINUTE, db, get_config, has, lookup, save, write

GUILD_ID = int(os.getenv("DISCORD_GUILD_ID") or 0)
def missing_intents(intents, flags):
    missing = []
    if intents.members and not (flags.gateway_guild_members or flags.gateway_guild_members_limited):
        missing.append("Server Members Intent")
    if intents.message_content and not (flags.gateway_message_content or flags.gateway_message_content_limited):
        missing.append("Message Content Intent")
    if intents.presences and not (flags.gateway_presence or flags.gateway_presence_limited):
        missing.append("Presence Intent")
    return missing


class StartupConfigurationError(Exception):
    pass


class WhiteBot(commands.InteractionBot):
    async def login(self, token):
        await super().login(token)
        app = await self.application_info()
        logging.info("Токен принадлежит приложению %s (ID %s)", app.name, app.id)
        missing = missing_intents(self.intents, app.flags)
        if missing:
            raise StartupConfigurationError(
                "Discord сообщает, что выключены: " + ", ".join(missing)
                + f". Включи их на https://discord.com/developers/applications/{app.id}/bot"
                " и нажми Save Changes."
            )


sync_flags = commands.CommandSyncFlags.default()
sync_flags.sync_global_commands = False
sync_flags.sync_commands_debug = False
sync_flags.allow_command_deletion = True
bot = WhiteBot(
    command_sync_flags=sync_flags,
    intents=d.Intents(guilds=True, members=True, messages=True, message_content=True, voice_states=True,
                      moderation=True, presences=os.getenv("DISCORD_PRESENCES") == "1"),
    test_guilds=[GUILD_ID] if GUILD_ID else None, allowed_mentions=d.AllowedMentions.none(),
)
SERVER_MANAGER = d.Permissions(manage_guild=True)
config_lock = asyncio.Lock()
headquarters_cleanup_lock = asyncio.Lock()
last_streak_day = None
last_room_presence = None


def enabled(guild):
    return guild and guild.id == GUILD_ID


async def report(inter, heading, lines, name):
    content = "\n".join(lines)
    if not content:
        return await inter.edit_original_response(content=f"{heading} · замечаний нет.")
    if len(content) < 1800:
        return await inter.edit_original_response(content=f"**{heading}**\n{content}")
    await inter.edit_original_response(content=heading, file=d.File(io.BytesIO(content.encode()), f"{name}.txt"))


@bot.slash_command(description="Применить настройки White к существующим каналам и ролям", default_member_permissions=SERVER_MANAGER)
async def setup(inter):
    if not enabled(inter.guild) or not server.can_configure(inter.author):
        return await respond(inter, "Команда доступна администратору или руководству с правом управления сервером.")
    if config_lock.locked():
        return await respond(inter, "Настройка уже выполняется.")
    await inter.response.defer(ephemeral=True)
    async with config_lock:
        await rules.capture_legacy(inter.guild)
        roles_ordered = await server.install(inter.guild)
        for member in inter.guild.members:
            activity.seed(member)
    message = "✅ Настройки White применены. Существующие каналы и роли сохранены."
    if not roles_ordered:
        message += f"\n⚠️ {server.ROLE_ORDER_WARNING}"
    await inter.edit_original_response(content=message)


@bot.slash_command(description="Очистить сервер: удалить каналы, роли и исключить участников")
async def wipe(inter):
    if not enabled(inter.guild) or inter.author.id != wipe_server.OPERATOR_ID:
        return await respond(inter, wipe_server.DENIED)
    if config_lock.locked():
        return await respond(inter, "Дождись завершения текущей операции.")
    await inter.response.send_modal(wipe_server.ConfirmWipe(inter.guild, bot.http, config_lock))


async def rules_import(inter, channel=None, file=None):
    if not enabled(inter.guild) or not server.can_configure(inter.author):
        return await respond(inter, "Команда доступна администратору или руководству с правом управления сервером.")
    if config_lock.locked():
        return await respond(inter, "Настройка уже выполняется.")
    await inter.response.defer(ephemeral=True)
    async with config_lock:
        target = lookup(inter.guild, "rules", "channels")
        if (channel is None) == (file is None):
            raise ValueError("Выбери канал с правилами или прикрепи текстовый файл.")
        if channel:
            if target and target.id == channel.id:
                raise ValueError("Выбери исходный канал с правилами.")
            config = await rules.capture(inter.guild, channel)
        else:
            if file.size > 256_000 or not file.filename.lower().endswith((".txt", ".md")):
                raise ValueError("Прикрепи файл .txt или .md размером до 256 КБ.")
            try:
                text = (await file.read()).decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValueError("Сохрани текст правил в UTF-8.") from None
            config = rules.store(inter.guild, file.filename, [text.strip()])
        if target:
            await server.publish(inter.guild, config, "rules", target)
    await inter.edit_original_response(content=f"📜 Правила сохранены. Страниц: {len(config['rules_text'])}.")


@bot.slash_command(description="Назначить каналы White через кнопки", default_member_permissions=SERVER_MANAGER)
async def admin(inter):
    await open_admin(inter)


async def open_admin(inter):
    if not enabled(inter.guild) or not server.can_configure(inter.author):
        return await respond(inter, "Настройка доступна администратору или руководству с правом управления сервером.")
    await inter.response.send_message(embed=status_embed(inter.guild),
                                      view=AdminPanel(inter.guild, config_lock), ephemeral=True)


async def server_audit(inter):
    if not enabled(inter.guild) or not server.can_configure(inter.author):
        return await respond(inter, "Команда доступна администратору или руководству с правом управления сервером.")
    await inter.response.defer(ephemeral=True)
    await report(inter, "Аудит White", await server.audit(inter.guild), "server_audit")


async def inactive(inter):
    if not enabled(inter.guild) or not inter.author.guild_permissions.administrator:
        return await respond(inter, "Команда доступна администрации White.")
    await inter.response.defer(ephemeral=True)
    candidates = await activity.inactive(inter.guild)
    await report(inter, "Неактив 30 дней", [f"{m.mention} · {m.id}" for m in candidates], "inactive")


async def can_read_stats(inter):
    if enabled(inter.guild) and (inter.author.guild_permissions.administrator or activity.enrolled(inter.author)):
        return True
    await respond(inter, "Статистика доступна участникам White.")
    return False


async def rank(inter, member: d.Member = None):
    if not await can_read_stats(inter):
        return
    member = member or inter.author
    total = activity.xp(member)
    level = activity.level(total)
    if level < len(LEVELS):
        remaining = LEVELS[level] - total
        minutes = (remaining + VOICE_XP_PER_MINUTE - 1) // VOICE_XP_PER_MINUTE
        hours, mins = divmod(minutes, 60)
        progress = f"До уровня {level + 1}: **{remaining} XP** (≈ {hours} ч {mins} мин в войсе)"
    else:
        progress = "🏆 Максимальный уровень"
    await respond(inter, f"**Уровень {level}** · {'⭐' * level or '0 звёзд'} · {member.mention}\n"
                         f"**{total} XP**\n{progress}")


async def streak(inter, member: d.Member = None):
    if not await can_read_stats(inter):
        return
    member = member or inter.author
    if not activity.enrolled(member):
        return await respond(inter, "Голосовые серии доступны участникам клана.")
    item = streaks.state(member)
    if item and item["hot"]:
        text = f"🔥 Дней подряд в голосовых: **{item['hot']}**"
    elif item and item["cold"]:
        text = f"❄️ Пропущено дней подряд: **{item['cold']}**"
    else:
        text = "Голосовая серия ещё не началась."
    await respond(inter, f"{member.mention}\n{text}\nДни считаются по Москве.")


async def activity_command(inter, member: d.Member = None):
    if not await can_read_stats(inter):
        return
    member = member or inter.author
    item = activity.get_activity(member)
    if not item:
        return await respond(inter, "Данные активности ещё не записаны.")
    await respond(inter, f"**Активность** · {member.mention}\nСообщений: {item['messages']}\n"
                         f"Минут в голосовых: {item['voice_ms'] // 60000}\nПоследняя активность: <t:{item['last'] // 1000}:R>")


async def top(inter):
    if not await can_read_stats(inter):
        return
    values = db.execute("SELECT user,total FROM xp WHERE guild=? ORDER BY total DESC,user", (str(inter.guild.id),))
    members = [item for item in values if inter.guild.get_member(int(item["user"]))][:10]
    lines = [f"{i}. <@{item['user']}> · {item['total']} XP" for i, item in enumerate(members, 1)]
    await respond(inter, "\n".join(lines) or "Таблица пока пуста.")


async def promote(inter, member):
    if not enabled(inter.guild) or (not has(inter.author, REVIEWERS) and inter.author.id != inter.guild.owner_id):
        return await respond(inter, "Перевод в состав доступен штабу.")
    if not has(member, ("trial",)):
        return await respond(inter, "Выбери пробника.")
    await inter.response.defer(ephemeral=True)
    await member.edit(roles=recruitment.roles_after(member, ("trial",), ("member",), get_config(inter.guild)), reason=server.REASON)
    await inter.edit_original_response(content=f"{member.mention} теперь в основном составе.")
    await server.log(inter.guild, "Перевод в основной состав", f"{inter.author.mention} · {member.mention}", True)


async def staff_tools(inter, action):
    guild = inter.guild
    if inter.author.id != guild.owner_id and not has(inter.author, HIGH_STAFF):
        return await respond(inter, "Действие доступно старшему составу.")
    if action == "move-hq":
        target = lookup(guild, "voice", "channels")
        source = inter.author.voice.channel if inter.author.voice else None
        if not isinstance(target, d.VoiceChannel):
            return await respond(inter, "Голосовой канал штаба ещё не настроен.")
        if source != target:
            return await respond(inter, "Подключись к голосовому каналу «Штаб White», чтобы собрать участников.")
        candidates = [
            (channel, member)
            for channel in guild.voice_channels
            if channel != target and rooms.find(channel)
            for member in channel.members
            if not member.bot and target.permissions_for(member).connect
        ]
        if not candidates:
            return await respond(inter, "Во временных комнатах нет участников, которых можно перенести.")
        await inter.response.defer(ephemeral=True)
        moved = failed = 0
        for channel, member in candidates:
            if not member.voice or member.voice.channel != channel:
                continue
            try:
                await member.move_to(target, reason=f"Сбор в штабе от {inter.author.id}")
            except d.HTTPException:
                failed += 1
                logging.warning("Не удалось перенести участника %s в штаб", member.id)
            else:
                moved += 1
        return await inter.edit_original_response(content=themed_text(guild, f"🎧 Перенесено в {target.mention} · {moved}. Ошибок · {failed}."))
    if action == "resource-add":
        return await inter.response.send_modal(title="📦 Приход или расход", custom_id="bs:tools:resource-save",
            components=[
                d.ui.TextInput(label="Ресурс", custom_id="resource", placeholder="Деньги, кусты, порошок…", max_length=50),
                d.ui.TextInput(label="Изменение остатка", custom_id="amount", placeholder="5000 или -5000", max_length=13),
                d.ui.TextInput(label="Комментарий", custom_id="note", required=False, max_length=120),
            ])
    if action == "resource-save":
        resource = " ".join(inter.text_values["resource"].casefold().split())
        amount = inter.text_values["amount"].strip()
        if not resource or not amount.lstrip("+-").isascii() or not amount.lstrip("+-").isdecimal():
            return await respond(inter, "Укажи название ресурса и целое число, например 5000 или -5000.")
        try:
            delta = int(amount)
        except ValueError:
            return await respond(inter, "Укажи целое число с одним знаком.")
        if not delta or abs(delta) >= 10**12:
            return await respond(inter, "Укажи ненулевое изменение меньше триллиона по модулю.")
        write("INSERT INTO resource_ledger(guild,actor,resource,amount,note) VALUES (?,?,?,?,?)",
              str(guild.id), str(inter.author.id), resource, delta, inter.text_values.get("note", "").strip())
        return await respond(inter, f"Записано: {d.utils.escape_markdown(resource)} · {delta:+,}.")
    await inter.response.defer(ephemeral=True)
    balances = db.execute("SELECT resource,SUM(amount) AS total FROM resource_ledger WHERE guild=? GROUP BY resource ORDER BY resource",
                          (str(guild.id),)).fetchall()
    recent = db.execute("SELECT actor,resource,amount,note FROM resource_ledger WHERE guild=? ORDER BY id DESC LIMIT 10",
                        (str(guild.id),)).fetchall()
    lines = [f"{d.utils.escape_markdown(row['resource'])} · {row['total']:,}" for row in balances]
    if recent:
        lines += ["", "**Последние операции**"]
        lines += [d.utils.escape_markdown(f"{row['resource']} · {row['amount']:+,} · {row['note']}") + f" · <@{row['actor']}>"
                  for row in recent]
    await report(inter, "Склад White", lines or ["Записей пока нет."], "white-resources")


async def tools_action(inter, action):
    if action in ("resources", "resource-add", "resource-save", "move-hq"):
        return await staff_tools(inter, action)
    if action == "admin":
        return await open_admin(inter)
    if action == "refresh-apps":
        if not has(inter.author, ("boss", "deputy")) and not inter.author.guild_permissions.administrator:
            return await respond(inter, "Обновлять карточки может руководство.")
        if config_lock.locked():
            return await respond(inter, "Настройка уже выполняется.")
        await inter.response.defer(ephemeral=True)
        async with config_lock:
            checked, missing, failed = await recruitment.restore(inter.guild, bot.fetch_user)
        return await inter.edit_original_response(
            content=f"🔄 Проверено карточек: {checked}. Недоступно: {missing}. Ошибок: {failed}.")
    if action == "invite":
        if not has(inter.author, ("boss", "deputy")) and inter.author.id != inter.guild.owner_id:
            return await respond(inter, "Приглашать могут Босс и Замы.")
        channel = lookup(inter.guild, "verify", "channels")
        if not isinstance(channel, d.TextChannel):
            return await respond(inter, "Канал верификации ещё не настроен.")
        await inter.response.defer(ephemeral=True)
        invite = await channel.create_invite(max_age=86400, max_uses=1, unique=True,
                                             reason=f"Приглашение от {inter.author.id}")
        await inter.edit_original_response(content=f"🔗 {invite.url}\nОдин вход, действует 24 часа.")
        return await server.log(inter.guild, "Приглашение создано", inter.author.mention, True)
    if action in ("audit", "inactive"):
        handler = server_audit if action == "audit" else inactive
        return await handler(inter)
    if action.startswith("rules"):
        if not server.can_configure(inter.author):
            return await respond(inter, "Импорт правил доступен администратору или руководству с правом управления сервером.")
        if action == "rules":
            return await respond(inter, "📜 Откуда перенести правила?", buttons=[
                server.button("tools:rules-pick", "Из канала", emoji="💬"),
                server.button("tools:rules-upload", "Из файла", emoji="📎"),
            ])
        if action == "rules-pick":
            return await respond(inter, "Выбери исходный текстовый канал.", buttons=[
                d.ui.ChannelSelect(custom_id="bs:tools:rules-channel",
                                   channel_types=[d.ChannelType.text, d.ChannelType.news]),
            ])
        if action == "rules-channel":
            channel = inter.guild.get_channel(int(inter.values[0]))
            if not isinstance(channel, d.TextChannel):
                return await respond(inter, "Выбери текстовый канал этого сервера.")
            return await rules_import(inter, channel=channel)
        if action == "rules-upload":
            return await inter.response.send_modal(title="📜 Импорт правил", custom_id="bs:tools:rules-file",
                components=[d.ui.Label("Файл правил (.txt или .md)", d.ui.FileUpload(custom_id="rules_file"))])
        if action == "rules-file":
            files = inter.resolved_values.get("rules_file", [])
            if files:
                return await rules_import(inter, file=files[0])
            return await respond(inter, "Прикрепи файл правил.")
        return
    if action in ("promote", "promote-member"):
        if not has(inter.author, REVIEWERS) and inter.author.id != inter.guild.owner_id:
            return await respond(inter, "Перевод в состав доступен штабу.")
        if action == "promote":
            return await respond(inter, "Выбери пробника для перевода.", buttons=[
                d.ui.UserSelect(custom_id="bs:tools:promote-member", placeholder="Пробник"),
            ])
        member = inter.guild.get_member(int(inter.values[0]))
        if not member:
            return await respond(inter, "Участник не найден на сервере.")
        return await promote(inter, member)
    if not await can_read_stats(inter):
        return
    if action == "stats":
        return await respond(inter, "📊 Статистика White", buttons=[
            server.button("tools:rank", "Мой уровень", emoji="⭐"),
            server.button("tools:streak", "Моя серия", emoji="🔥"),
            server.button("tools:activity", "Моя активность", emoji="📈"),
            server.button("tools:top", "Топ XP", emoji="🏆"),
            server.button("tools:profile-pick", "Найти участника", emoji="👤"),
        ])
    if action == "profile-pick":
        return await respond(inter, "Выбери, чью статистику посмотреть.", buttons=[
            d.ui.UserSelect(custom_id="bs:tools:profile", placeholder="Участник"),
        ])
    if action == "profile":
        member = inter.guild.get_member(int(inter.values[0]))
        if not member or not activity.enrolled(member):
            return await respond(inter, "Статистика доступна для участников состава.")
        total = activity.xp(member)
        item = activity.get_activity(member)
        series = streaks.state(member)
        series_text = "—"
        if series and series["hot"]:
            series_text = f"🔥{series['hot']}"
        elif series and series["cold"]:
            series_text = f"❄️{series['cold']}"
        return await respond(inter, f"{member.mention} · **{total} XP** · уровень {activity.level(total)}\n"
                                   f"Серия: {series_text}\nСообщений: {item['messages'] if item else 0}\n"
                                   f"Минут в войсе: {item['voice_ms'] // 60000 if item else 0}")
    handler = {"rank": rank, "streak": streak, "activity": activity_command, "top": top}.get(action)
    if handler:
        await handler(inter)


async def dispatch(inter, custom_id):
    if not enabled(inter.guild) or not custom_id.startswith("bs:"):
        return
    _, action, *parts = custom_id.split(":")
    if action == "tools" and parts:
        return await tools_action(inter, parts[0])
    if action == "review":
        return await recruitment.review(inter, parts[0], int(parts[1]))
    if action == "room":
        return await rooms.room_action(inter, parts[0])
    if action.startswith(("verify", "apply")):
        return await recruitment.onboarding(inter, action)


async def interaction_error(inter, error):
    logging.error("Ошибка взаимодействия", exc_info=(type(error), error, error.__traceback__))
    text = "Действие не завершено. " + describe_error(error)[:300]
    if inter.response.is_done():
        await inter.followup.send(text, ephemeral=True)
    else:
        await respond(inter, text)


@bot.event
async def on_slash_command_error(inter, error):
    await interaction_error(inter, getattr(error, "original", error))


@bot.event
async def on_message_interaction(inter):
    try:
        await dispatch(inter, inter.component.custom_id or "")
    except Exception as error:
        await interaction_error(inter, error)


@bot.event
async def on_modal_submit(inter):
    try:
        await dispatch(inter, inter.custom_id)
    except Exception as error:
        await interaction_error(inter, error)


@bot.event
async def on_member_join(member):
    guild = member.guild
    if not enabled(guild) or member.bot or not get_config(guild).get("ready"):
        return
    activity.record(member)
    await server.sync_temporary_booster(member)
    role = lookup(guild, "unverified", "roles")
    if role:
        await member.add_roles(role, reason=server.REASON)
    channel = lookup(guild, "verify", "channels")
    if channel:
        try:
            await channel.send(
                f"{member.mention}, нажми кнопку выше, чтобы изменить ник и получить доступ к серверу.",
                allowed_mentions=d.AllowedMentions(users=[member]), delete_after=60,
            )
        except d.HTTPException:
            logging.exception("Не удалось отправить приглашение к верификации для %s", member.id)
    await server.log(guild, "Участник присоединился", f"{member.mention} · ожидает верификацию")


@bot.event
async def on_member_remove(member):
    if not enabled(member.guild) or member.bot:
        return
    write("UPDATE applications SET status='left' WHERE guild=? AND applicant=? AND status IN ('open','claimed')",
          str(member.guild.id), str(member.id))
    await server.log(member.guild, "Участник покинул сервер", f"{member.mention} · {member.id}")


@bot.event
async def on_member_update(before, after):
    if not enabled(after.guild):
        return
    activity.seed(after)
    if before.premium_since != after.premium_since or before.roles != after.roles:
        try:
            await server.sync_temporary_booster(after)
        except d.HTTPException:
            logging.exception("Не удалось обновить роль бустера участнику %s", after.id)
    if before.roles != after.roles:
        if activity.enrolled(after) and not activity.enrolled(before):
            await streaks.sync_member(after, streaks.today_msk(), activity.voice_eligible(after, after.voice))
        try:
            await server.sync_clan_ping(after)
            await server.sync_deputy(after, remove_if_unassigned=has(before, POSTS))
        except d.HTTPException:
            logging.exception("Не удалось обновить служебные роли участника %s", after.id)
    changes = []
    if before.nick != after.nick:
        changes.append(f"{before.display_name} → {after.display_name}")
    for title, roles in (("Выданы", set(after.roles) - set(before.roles)), ("Сняты", set(before.roles) - set(after.roles))):
        if roles:
            changes.append(f"{title} · " + ", ".join(role.mention for role in roles))
    if changes:
        await server.log(after.guild, "Участник обновлён", after.mention + "\n" + "\n".join(changes))


@bot.event
async def on_message(message):
    if (message.guild is None and message.author.id == wipe_server.OPERATOR_ID
            and message.content.strip() in ("!wipe", "/wipe")):
        guild = bot.get_guild(GUILD_ID)
        if guild is None or guild.unavailable:
            await message.channel.send("Настроенный сервер сейчас недоступен.")
        else:
            await message.channel.send(
                f"Полная очистка сервера **{d.utils.escape_markdown(guild.name)}** (`{guild.id}`). "
                "Каналы, история, роли и данные бота будут удалены, участники исключены.",
                view=wipe_server.WipePrompt(guild, bot.http, config_lock),
            )
        return
    if enabled(message.guild):
        await asyncio.gather(activity.message_activity(message), forward_announcement(message), relay_news(message))


@bot.event
async def on_raw_message_delete(payload):
    if payload.guild_id != GUILD_ID:
        return
    message = payload.cached_message
    if message and message.author.bot:
        return
    guild = bot.get_guild(payload.guild_id)
    if not guild:
        return
    author = message.author.mention if message else "Автор неизвестен"
    body = (message.content or "Сообщение было без текста.") if message else "Текст сообщения недоступен."
    await server.log(guild, "Сообщение удалено",
                     f"**Автор** · {author}\n**Канал** · <#{payload.channel_id}>\n\n{body}")


@bot.event
async def on_message_edit(before, after):
    if enabled(after.guild) and not after.author.bot and before.content != after.content:
        old_text = before.content[:1800] or "(без текста)"
        new_text = after.content[:1800] or "(без текста)"
        await server.log(after.guild, "Сообщение изменено",
                         f"**Автор** · {after.author.mention}\n**Канал** · {after.channel.mention}\n"
                         f"[Открыть сообщение]({after.jump_url})\n\n**Было**\n{old_text}\n\n**Стало**\n{new_text}")


@bot.event
async def on_raw_bulk_message_delete(payload):
    guild = bot.get_guild(payload.guild_id)
    if enabled(guild):
        await server.log(guild, "Массовое удаление сообщений", f"<#{payload.channel_id}> · удалено {len(payload.message_ids)}")


async def clear_empty_headquarters(guild, channel):
    config = get_config(guild)
    if not isinstance(channel, d.VoiceChannel) or channel != lookup(guild, "voice", "channels", config):
        return
    if any(not member.bot for member in channel.members):
        return
    cutoff = d.utils.utcnow()
    async with headquarters_cleanup_lock:
        if any(not member.bot for member in channel.members):
            return
        panel = get_config(guild)["panels"].get("voice", {})
        panel_id = int(panel["message"]) if panel.get("channel") == str(channel.id) else None
        permissions = channel.permissions_for(guild.me)
        if not permissions.manage_messages or not permissions.read_message_history:
            logging.warning("Не удалось очистить чат штаба. Нужны права управления сообщениями и чтения истории.")
            return
        deleted = await channel.purge(limit=None, before=cutoff, check=lambda message: message.id != panel_id)
        if deleted:
            logging.info("После выхода из штаба удалено сообщений: %d.", len(deleted))


@bot.event
async def on_voice_state_update(member, before, after):
    if not enabled(member.guild):
        return
    jobs = [activity.voice_change(member, before, after)]
    if before.channel != after.channel:
        jobs.extend([
            rooms.voice_change(member, before, after),
            server.log(member.guild,
                       "Участник перешёл в другой войс" if before.channel and after.channel else
                       "Участник вошёл в войс" if after.channel else "Участник вышел из войса",
                       f"**Участник** · {member.mention}\n"
                       f"**Откуда** · {getattr(before.channel, 'mention', 'вне канала')}\n"
                       f"**Куда** · {getattr(after.channel, 'mention', 'вне канала')}"),
        ])
        if before.channel and not member.bot:
            jobs.append(clear_empty_headquarters(member.guild, before.channel))
        if activity.voice_eligible(member, after) or activity.voice_eligible(member, before):
            jobs.append(streaks.sync_member(member, streaks.today_msk(), True))
    results = await asyncio.gather(*jobs, return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            logging.error("Ошибка голосового события", exc_info=(type(result), result, result.__traceback__))


AUDIT_EVENTS = {
    "channel_create": "Канал создан", "channel_update": "Канал изменён", "channel_delete": "Канал удалён",
    "overwrite_create": "Доступ к каналу добавлен", "overwrite_update": "Доступ к каналу изменён",
    "overwrite_delete": "Доступ к каналу удалён", "role_create": "Роль создана",
    "role_update": "Роль изменена", "role_delete": "Роль удалена", "kick": "Участник исключён",
    "ban": "Участник заблокирован", "unban": "Блокировка снята", "message_delete": "Сообщение удалено через модерацию",
    "message_bulk_delete": "Сообщения массово удалены", "member_role_update": "Изменены роли участника",
    "member_update": "Изменены данные участника",
}


@bot.event
async def on_guild_audit_log_entry_create(entry):
    title = AUDIT_EVENTS.get(entry.action.name)
    if enabled(entry.guild) and title:
        target = getattr(entry.target, "mention", None) or getattr(entry.target, "name", None)
        target_id = getattr(entry.target, "id", None)
        target = target or (f"ID {target_id}" if target_id else "Объект недоступен")
        await server.log(entry.guild, title, f"**Кто** · {getattr(entry.user, 'mention', 'неизвестно')}"
                         f"\n**Объект** · {target}\n**Причина** · {entry.reason or 'не указана'}", True)


@tasks.loop(minutes=1)
async def count_voice():
    global last_streak_day
    guild = bot.get_guild(GUILD_ID)
    if guild and bot.is_ready():
        try:
            await activity.voice_tick(guild)
        except Exception:
            logging.exception("Обновление голосового актива")
        today = streaks.today_msk()
        if today != last_streak_day and get_config(guild).get("ready"):
            try:
                await streaks.daily(guild, today)
            except Exception:
                logging.exception("Обновление голосовых серий")
            else:
                last_streak_day = today
    for key, (_, expires) in list(recruitment.drafts.items()):
        if expires < time.monotonic():
            recruitment.drafts.pop(key, None)


@tasks.loop(seconds=15)
async def show_rooms_in_profile():
    global last_room_presence
    guild = bot.get_guild(GUILD_ID)
    if not guild or not bot.is_ready():
        return
    counts = rooms.public_room_counts(guild)
    if counts == last_room_presence:
        return
    try:
        await bot.change_presence(activity=d.Game(name=rooms.presence_text(counts)))
    except d.DiscordException:
        logging.exception("Не удалось обновить статус комнат")
    else:
        last_room_presence = counts


@tasks.loop(hours=1)
async def check_inactive():
    guild = bot.get_guild(GUILD_ID)
    if guild and bot.is_ready():
        try:
            await activity.inactive(guild, enforce=True)
        except Exception:
            logging.exception("Проверка неактива")


@tasks.loop(minutes=1)
async def refresh_clan_info():
    guild = bot.get_guild(GUILD_ID)
    if not guild or not bot.is_ready() or config_lock.locked():
        return
    async with config_lock:
        config = get_config(guild)
        channel = lookup(guild, "info", "channels", config)
        if not config.get("ready") or channel is None:
            return
        members = [member for member in guild.members if not member.bot and has(member, CLAN, config)]
        online = str(sum(member.status != d.Status.offline for member in members)) if bot.intents.presences else "недоступно"
        in_voice = sum(member.voice is not None and member.voice.channel is not None for member in members)
        text = (
            "**🤍 WHITE · ROB RUN**\n"
            "Клан для ПВП, рейдов и ПВЕ-фарма. Новички начинают с испытательного срока.\n\n"
            f"👥 **В составе** · {len(members)}\n"
            f"🟢 **В сети** · {online}\n"
            f"🎧 **В голосовых** · {in_voice}"
        )
        try:
            await server.publish(guild, config, "info", channel, info_text=text)
        except d.HTTPException:
            logging.exception("Не удалось обновить сведения о клане White")
        rules_channel = lookup(guild, "rules", "channels", config)
        if rules_channel and rules.wipe_plan(guild, config) != config.get("wipe_plan_text"):
            try:
                await rules.publish(guild, config, rules_channel)
            except (d.HTTPException, ValueError):
                logging.exception("Не удалось обновить ответственных в плане вайпа")


@bot.event
async def on_ready():
    global last_room_presence
    last_room_presence = None
    logging.info("White Bot подключён как %s", bot.user)
    guild = bot.get_guild(GUILD_ID)
    if guild is None:
        joined = ", ".join(f"{item.name} (ID {item.id})" for item in bot.guilds) or "нет серверов"
        logging.error("Сервер DISCORD_GUILD_ID=%s недоступен. White Bot подключён к серверам: %s. "
                      "Сверь ID сервера и приглашение бота.", GUILD_ID, joined)
    else:
        logging.info("Сервер для слэш-команд: %s (ID %s)", guild.name, guild.id)
        logging.info("Команды White Bot: %s.", ", ".join(sorted(f"/{command.name}" for command in bot.slash_commands)))
    if guild and ((config := get_config(guild)).get("ready") or config.get("reset_state")):
        needs_update = config.get("reset_state") or config.get("style_version") != server.STYLE_VERSION
        if needs_update and not config_lock.locked():
            async with config_lock:
                try:
                    await rules.capture_legacy(guild)
                    await server.install(guild)
                except (d.HTTPException, ValueError):
                    logging.exception("Не удалось обновить оформление White")
        if not config_lock.locked():
            async with config_lock:
                try:
                    await server.enable_voice_activation(guild)
                except d.HTTPException:
                    logging.exception("Не удалось включить активацию по голосу на сервере")
        try:
            await rooms.restore_rooms(guild)
        except d.HTTPException:
            logging.exception("Не удалось восстановить временные комнаты")
        async with config_lock:
            signature = theme_signature(guild)
            config = get_config(guild)
            refresh_theme = config.get("emoji_theme_signature", []) != signature
            _, _, failed = await recruitment.restore(guild, bot.fetch_user, refresh_theme=refresh_theme)
            if refresh_theme and not failed:
                config = get_config(guild)
                config["emoji_theme_signature"] = signature
                save(guild, config)
        already_started = count_voice.is_running()
        if not already_started:
            for member in guild.members:
                activity.seed(member)
                try:
                    await server.sync_temporary_booster(member)
                    await server.sync_deputy(member)
                except d.HTTPException:
                    logging.exception("Не удалось проверить буст участника %s", member.id)
                if activity.enrolled(member):
                    try:
                        await activity.sync_stars(member)
                    except d.HTTPException:
                        logging.exception("Проверка роли XP для %s", member.id)
    if not count_voice.is_running():
        count_voice.start()
    if not check_inactive.is_running():
        check_inactive.start()
    if not show_rooms_in_profile.is_running():
        show_rooms_in_profile.start()
    if not refresh_clan_info.is_running():
        refresh_clan_info.start()


def run():
    configure_console()
    token = os.getenv("DISCORD_TOKEN")
    if not token or not GUILD_ID:
        raise SystemExit("Укажи DISCORD_TOKEN и DISCORD_GUILD_ID в переменных окружения или .env.")
    try:
        bot.run(token)
    except StartupConfigurationError as error:
        raise SystemExit(str(error)) from None
