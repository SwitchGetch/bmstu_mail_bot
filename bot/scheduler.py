import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from telegram import Bot, InputMediaDocument
from telegram.constants import ParseMode
from telegram.error import TelegramError

import bot.database as db
from bot.mail_checker import fetch_new_messages, format_message, get_attachment_files
import config

logger = logging.getLogger(__name__)


async def _send_text(bot: Bot, chat_id: int, text: str, letter: dict) -> None:
    try:
        await bot.send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.MARKDOWN_V2)
    except TelegramError:
        try:
            plain = (
                f"📨 Новое письмо\n\n"
                f"От: {letter['from']}\n"
                f"Тема: {letter['subject']}\n"
                f"Дата: {letter['date']}\n"
                f"{'—' * 20}\n"
                f"{letter['body'][:3500]}"
            )
            await bot.send_message(chat_id=chat_id, text=plain)
        except TelegramError:
            logger.exception("Критическая ошибка отправки пользователю %d", chat_id)


async def _check_user(bot: Bot, chat_id: int, login: str, password: str) -> None:
    last_uid = db.get_last_uid(chat_id)
    letters, new_last_uid = fetch_new_messages(login, password, last_uid)

    if letters is None:
        db.set_active(chat_id, False)
        logger.warning("Автологаут chat_id=%d — не удалось авторизоваться", chat_id)
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=(
                    "⚠️ Не удалось войти в почту МГТУ с твоими данными.\n"
                    "Возможно, пароль изменился.\n\n"
                    "Мониторинг остановлен. Используй /login чтобы войти снова."
                )
            )
        except TelegramError:
            logger.exception("Не удалось отправить уведомление chat_id=%d", chat_id)
        return

    if new_last_uid > last_uid:
        db.set_last_uid(chat_id, new_last_uid)

    for letter in letters:
        text = format_message(letter)
        attachments = get_attachment_files(letter)

        await _send_text(bot, chat_id, text, letter)

        if attachments:
            media_group = []
            for filename, file_bytes in attachments:
                file_bytes.seek(0)
                media_group.append(InputMediaDocument(media=file_bytes, filename=filename))
            try:
                await bot.send_media_group(chat_id=chat_id, media=media_group)
            except TelegramError:
                logger.exception("Ошибка отправки медиагруппы пользователю %d", chat_id)


async def check_all_users(bot: Bot) -> None:
    users = db.get_active_users()
    logger.info("Проверяю почту для %d пользователей", len(users))

    tasks = []
    for user in users:
        chat_id: int = user["chat_id"]
        login: str = user["login"]
        password = db.get_password(chat_id)
        if password is None:
            logger.warning("Не удалось получить пароль для chat_id=%d", chat_id)
            continue
        tasks.append(_check_user(bot, chat_id, login, password))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            logger.exception("Необработанная ошибка при проверке почты: %s", result)


def start_scheduler(bot: Bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        check_all_users,
        trigger="interval",
        minutes=config.CHECK_INTERVAL_MINUTES,
        kwargs={"bot": bot},
        id="mail_check",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("Планировщик запущен. Интервал: %d мин.", config.CHECK_INTERVAL_MINUTES)
    return scheduler