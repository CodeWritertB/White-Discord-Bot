import logging
import re
from http import HTTPStatus

import disnake as d


HTTP_ERRORS = {
    10003: "Канал не найден",
    10008: "Сообщение не найдено",
    10013: "Пользователь не найден",
    50001: "Боту закрыт доступ",
    50007: "Личные сообщения пользователя недоступны",
    50013: "Боту не хватает прав",
    50035: "Discord отклонил параметры запроса",
}


def describe_error(error):
    if isinstance(error, d.HTTPException):
        explanation = HTTP_ERRORS.get(error.code) or {
            HTTPStatus.FORBIDDEN: "Discord запретил операцию",
            HTTPStatus.NOT_FOUND: "Объект не найден",
            HTTPStatus.TOO_MANY_REQUESTS: "Discord ограничил частоту запросов",
        }.get(error.status, "Ошибка запроса к Discord")
        return f"{explanation} (HTTP {error.status}, код Discord {error.code})"
    if isinstance(error, TimeoutError):
        return "Время ожидания истекло"
    return str(error) or type(error).__name__


class RussianConsole(logging.Formatter):
    levels = {logging.DEBUG: "ОТЛАДКА", logging.INFO: "ИНФО", logging.WARNING: "ПРЕДУПРЕЖДЕНИЕ",
              logging.ERROR: "ОШИБКА", logging.CRITICAL: "КРИТИЧЕСКАЯ ОШИБКА"}
    messages = {
        "logging in using static token": "Вход в Discord по токену бота.",
        "Cleaning up tasks.": "Бот завершает фоновые задачи.",
        "All tasks finished cancelling.": "Фоновые задачи остановлены.",
        "Closing the event loop.": "Бот завершил работу.",
        "Command synchronization task has finished": "Синхронизация слэш-команд завершена.",
        "Task exception was never retrieved": "Необработанная ошибка фоновой задачи.",
        "Got a request to RESUME the websocket.": "Discord запросил восстановление соединения.",
    }

    def format(self, record):
        message = record.getMessage()
        if record.name.startswith(("disnake.", "asyncio")):
            message = self.translate(message)
        line = f"{self.formatTime(record, '%H:%M:%S')} | {self.levels.get(record.levelno, record.levelname)} | {message}"
        if record.exc_info and record.exc_info[1] is not None:
            line += f"\nПодробности: {describe_error(record.exc_info[1])}"
            stack = self.formatException(record.exc_info)
            line += "\n" + stack.replace("Traceback (most recent call last):", "Стек вызовов (последний вызов внизу):")
        return line

    def translate(self, message):
        if message in self.messages:
            return self.messages[message]
        if "has sent the IDENTIFY payload" in message:
            return "Отправлен запрос на подключение к Discord."
        if "has sent the RESUME payload" in message:
            return "Отправлен запрос на восстановление соединения с Discord."
        if "has successfully RESUMED session" in message:
            return "Соединение с Discord успешно восстановлено."
        if "has connected to Gateway:" in message:
            return "Подключение к шлюзу Discord установлено."
        if match := re.search(r"We are being rate limited\. Retrying in ([\d.]+) seconds", message):
            return f"Discord ограничил частоту запросов. Повтор через {match[1].replace('.', ',')} с."
        if match := re.match(r"Websocket closed with (\d+), (.*)\.", message):
            action = "бот попробует переподключиться" if "attempting" in match[2] else "переподключение невозможно"
            return f"Соединение с Discord закрыто. Код {match[1]}, {action}."
        if match := re.match(r"Cleaning up after (\d+) tasks", message):
            return f"Остановка фоновых задач. Количество задач: {match[1]}."
        return f"Сообщение библиотеки · {message}"


def configure_console():
    handler = logging.StreamHandler()
    handler.setFormatter(RussianConsole())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
