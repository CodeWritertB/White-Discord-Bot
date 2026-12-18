"""Store the rules text before replacing its Discord channel."""
import disnake as d

from .storage import HIGH_STAFF, ROLES, get_config, lookup, save
from .emoji_theme import themed_text

LEGACY_GUILD = 1575305374763061248
LEGACY_RULES_CHANNEL = 1575305952070991992
RULEBOOK = """**01 · 🤝 Общение**
Уважай игроков. Травля, угрозы, дискриминация и публикация чужих личных данных запрещены. Спорные ситуации разбирай со штабом в личке.

**02 · 💬 Discord**
Общайся по теме канала. Картинки и видео отправляй в соответствующие каналы. Без спама, навязчивой рекламы и массовых упоминаний без повода.

**03 · 🛡️ Мошенничество и подстава клана**
Запрещено обманывать соклановцев, присваивать общие ресурсы и использовать доверие или имя WHITE для мошенничества. Запрещены действия, из-за которых клан или его участники могут получить массовое обнуление, блокировки или потерять общую базу и ресурсы. Если заметил такое нарушение, сообщи штабу и передай детали.

**04 · 🎧 Сборы и вылазки**
На сборе слушай ответственного за состав, сообщай о выходе и не перебивай боевые команды. Время и место сбора смотри в объявлениях.

**05 · 📦 Ресурсы**
Согласовывай выдачу общих денег, кустов и других ресурсов с ответственным. Старший состав фиксирует приход и расход в канале учёта.

**06 · 🔒 Внутренняя информация**
Координаты, планы, отчёты и закрытая переписка остаются внутри клана. Публикацию записей переговоров согласуй с участниками.

**07 · 📋 Набор и активность**
Заполняй заявку честно. Новички начинают с испытательного срока. Если надолго пропадаешь, предупреди штаб. Через 30 дней без сообщений и голосовой активности бот может исключить участника.

**08 · ⚖️ Разбор нарушений**
Штаб рассматривает обстоятельства и историю нарушений. Возможны предупреждение, ограничение доступа или исключение. Вопрос по решению можно задать руководству в личке."""

WIPE_PLAN = """**09 · 🏴 План развития WHITE на вайпе**

**👑 Ответственные**
• {boss} — координация развития клана, сборов, распределения общих средств и контроля бизнесов.
• {business} — PvE, кусты, фермы и производство на главной базе.
{other_staff}

**01 · 🚀 Старт вайпа**
Каждый может приобрести стартовое жильё, экипировку и машину, необходимые для фарма. Приоритет общих накоплений — покупка клановой недвижимости и развитие главной базы. По возможности вкладываем свободные деньги в общую цель.

**02 · 🏠 Главная база**
Пропускаем покупку поселений первого и второго уровней за счёт клана. Копим сразу на поселение третьего уровня и размещаем там главный дом WHITE.
Переселяем {business} в первую очередь и обустраиваем территорию для производства, хранения и развития ферм.

**03 · 🌾 PvE и производство**
В течение всего вайпа найденные кусты отвозим {business} на главную базу. Посадку, производство и работу ферм организует {business}. Помогаем с доставкой необходимых ресурсов и сообщаем ответственным о находках.

**04 · 💰 Продажи и контроль бизнесов**
После обустройства главной базы организуем совместные выезды на продажу добычи, сбор ресурсов и бои за контроль бизнесов. Доход от общей деятельности направляем на развитие клана и снабжение состава.

**05 · ⚔️ Снабжение и расселение**
Из общих средств обеспечиваем участников полноценными комплектами экипировки: оружием, бронёй и необходимыми расходниками. По мере накопления покупаем транспорт и дома для соклановцев на территории третьего уровня.

**06 · 🏘️ Расширение**
Когда первое поселение обустроено и заселено, копим на дополнительную территорию, чтобы разместить весь состав WHITE. Дальнейшие покупки согласовываем с {boss} с учётом потребностей клана.

**Общий приоритет:** стартовое снаряжение → общая база третьего уровня → фермы {business} → продажи и бизнесы → фуллы, машины и дома → расширение.
Координаты базы, маршруты и время выездов обсуждаем внутри клана."""


def wipe_plan(guild, config):
    mentions = {}
    for key in HIGH_STAFF:
        role = lookup(guild, key, "roles", config)
        members = sorted((member for member in role.members if not member.bot), key=lambda member: member.id) if role else []
        holders = ", ".join(member.mention for member in members) or "свободна"
        mentions[key] = f"{role.mention if role else ROLES[key]} ({holders})"
    return WIPE_PLAN.format(boss=mentions["boss"], business=mentions["business"],
                            other_staff="\n".join(f"• {mentions[key]}" for key in HIGH_STAFF if key not in ("boss", "business")))


def sections(message):
    if message.content.strip():
        yield message.content
    for embed in message.embeds:
        if embed.title:
            yield f"**{embed.title}**"
        if embed.description:
            yield embed.description
        for field in embed.fields:
            yield f"**{field.name}**\n{field.value}"
        if embed.footer.text:
            yield embed.footer.text


def split_text(parts, limit=3800):
    output = []
    for part in parts:
        while len(part) > limit:
            boundary = part.rfind("\n", 0, limit)
            if boundary <= 0:
                boundary = limit
            output.append(part[:boundary])
            part = part[boundary:].lstrip("\n")
        if part:
            if output and len(output[-1]) + len(part) + 2 <= limit:
                output[-1] += "\n\n" + part
            else:
                output.append(part)
    return output


async def capture(guild, source):
    parts = []
    async for message in source.history(limit=None, oldest_first=True):
        if message.type not in (d.MessageType.default, d.MessageType.reply):
            continue
        parts.extend(sections(message))
    return store(guild, str(source.id), parts)


def store(guild, source, parts):
    texts = split_text(parts)
    if not texts:
        raise ValueError("В выбранном канале нет правил в тексте или embed.")
    config = get_config(guild)
    config["rules_source"] = source
    config["rules_text"] = texts
    save(guild, config)
    return config


async def capture_legacy(guild):
    config = get_config(guild)
    if config.get("rules_text") or guild.id != LEGACY_GUILD:
        return config
    source = guild.get_channel(LEGACY_RULES_CHANNEL)
    if source is None:
        try:
            source = await guild.fetch_channel(LEGACY_RULES_CHANNEL)
        except (d.NotFound, d.Forbidden):
            return config
    if isinstance(source, d.TextChannel):
        try:
            return await capture(guild, source)
        except (ValueError, d.Forbidden):
            pass
    return config


async def publish(guild, config, channel):
    tracked = config["panels"].get("rules_pages", {})
    ids = list(tracked.get("messages", [])) if tracked.get("channel") == str(channel.id) else []
    tracked = {"channel": str(channel.id), "messages": ids}
    config["panels"]["rules_pages"] = tracked
    plan = wipe_plan(guild, config)
    texts = [*config.get("rules_text", []), RULEBOOK, plan]
    for index, text in enumerate(texts):
        title = "🏴 WHITE · План вайпа" if index == len(texts) - 1 else "📜 Правила White" if index == 0 else "📜 Правила · продолжение"
        embed = d.Embed(title=themed_text(guild, title),
                        description=themed_text(guild, text.replace("BLACK SQUAD", "WHITE").replace("Black Squad", "White"))[:4096], color=0xa98658)
        message = None
        if index < len(ids):
            try:
                message = await channel.fetch_message(int(ids[index]))
            except d.NotFound:
                pass
        if message:
            if message.author.id != guild.me.id:
                raise ValueError("Сохранённая панель правил принадлежит другому приложению.")
            if not message.embeds or message.embeds[0].to_dict() != embed.to_dict():
                await message.edit(embed=embed, allowed_mentions=d.AllowedMentions.none())
        else:
            message = await channel.send(embed=embed, allowed_mentions=d.AllowedMentions.none())
            if index < len(ids):
                ids[index] = str(message.id)
            else:
                ids.append(str(message.id))
            save(guild, config)
    for message_id in ids[len(texts):]:
        try:
            message = await channel.fetch_message(int(message_id))
            if message.author.id == guild.me.id:
                await message.delete()
        except d.NotFound:
            pass
    del ids[len(texts):]
    config["wipe_plan_text"] = plan
    save(guild, config)
