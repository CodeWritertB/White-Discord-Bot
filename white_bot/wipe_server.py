import logging

import disnake as d

from .storage import db

OPERATOR_ID = 133839505948934144
DENIED = "У твоего аккаунта нет доступа к полной очистке."
REASON = "Полная очистка сервера по запросу уполномоченного аккаунта"


class WipePrompt(d.ui.View):
    def __init__(self, guild, http, lock):
        super().__init__(timeout=120)
        self.guild = guild
        self.http = http
        self.lock = lock

    @d.ui.button(label="Подтвердить очистку", style=d.ButtonStyle.danger)
    async def confirm(self, button, inter):
        if inter.guild is not None or inter.author.id != OPERATOR_ID:
            return await inter.response.send_message(DENIED, ephemeral=True)
        await inter.response.send_modal(ConfirmWipe(self.guild, self.http, self.lock))
        self.stop()


class ConfirmWipe(d.ui.Modal):
    def __init__(self, guild, http, lock):
        self.guild = guild
        self.http = http
        self.lock = lock
        super().__init__(
            title="Безвозвратная очистка сервера",
            components=[
                d.ui.TextInput(
                    label="Для удаления введи ОЧИСТИТЬ",
                    custom_id="confirmation",
                    placeholder="Каналы, история, роли, участники и данные бота",
                    max_length=8,
                )
            ],
            timeout=120,
        )

    async def callback(self, inter):
        guild = self.guild
        if inter.author.id != OPERATOR_ID or inter.guild_id not in (None, guild.id):
            return await inter.response.send_message(DENIED, ephemeral=True)
        if inter.text_values.get("confirmation", "").strip() != "ОЧИСТИТЬ":
            return await inter.response.send_message("Очистка отменена.", ephemeral=True)
        if self.lock.locked():
            return await inter.response.send_message("Дождись завершения текущей операции.", ephemeral=True)
        async with self.lock:
            await inter.response.defer(ephemeral=True)
            me = guild.me
            if not me or not all((me.guild_permissions.kick_members, me.guild_permissions.manage_roles,
                                  me.guild_permissions.manage_channels)):
                return await inter.edit_original_response(
                    content="Для очистки боту нужны права на исключение участников и управление ролями и каналами."
                )
            try:
                members = [member async for member in guild.fetch_members(limit=None)]
                roles = await guild.fetch_roles()
                channels = await self.http.get_all_guild_channels(guild.id)
            except d.HTTPException:
                logging.exception("Не удалось получить список объектов сервера %s", guild.id)
                return await inter.edit_original_response(content="Не удалось получить список объектов. Очистка отменена.")
            result = await wipe(guild, me, members, roles, channels, self.http, inter.channel_id)
            logging.info("Полная очистка сервера %s: %s", guild.id, result)
            try:
                await inter.edit_original_response(content=result)
            except d.HTTPException:
                logging.info("Итог очистки доступен в логах: исходный канал удалён или ответ истёк.")


async def remove(items, delete):
    removed = failed = 0
    for item_id in items:
        try:
            await delete(item_id, reason=REASON)
        except d.NotFound:
            removed += 1
        except d.HTTPException:
            failed += 1
            logging.exception("Не удалось удалить объект %s", item_id)
        else:
            removed += 1
    return f"{removed} успешно, {failed} с ошибкой"


async def wipe(guild, me, members, roles, channels, http, invoking_channel):
    members = [member for member in members if member.id not in (me.id, guild.owner_id)]
    kickable = {member.id: member for member in members if member.top_role < me.top_role}
    roles = [role for role in roles if not role.is_default() and not role.managed]
    deletable = {role.id: role for role in roles if role < me.top_role}
    # Leave the channel used by the interaction until the final request.
    channels.sort(key=lambda channel: (int(channel["id"]) == invoking_channel, channel["type"] == 4))

    async def kick(member_id, *, reason):
        await kickable[member_id].kick(reason=reason)

    async def delete_role(role_id, *, reason):
        await deletable[role_id].delete(reason=reason)

    with db:
        for table in ("settings", "applications", "xp", "activity", "xp_voice", "xp_chat",
                      "voice_streaks", "rooms", "room_preferences", "resource_ledger"):
            db.execute(f"DELETE FROM {table} WHERE guild=?", (str(guild.id),))

    member_result = await remove(kickable, kick)
    role_result = await remove(deletable, delete_role)
    channel_result = await remove((int(channel["id"]) for channel in channels), http.delete_channel)
    return (
        "Очистка завершена.\n"
        f"Участники — {member_result}, выше бота или на его уровне — {len(members) - len(kickable)}.\n"
        f"Роли — {role_result}, выше бота или на его уровне — {len(roles) - len(deletable)}.\n"
        f"Каналы — {channel_result}.\n"
        "Данные White Bot для этого сервера очищены."
    )
