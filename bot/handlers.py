import asyncio
import html
import logging

from telegram import Update
from telegram.ext import (
    ContextTypes, ConversationHandler, CommandHandler, MessageHandler, filters
)
from telegram.constants import ParseMode

import bot.database as db
from bot.mail_checker import test_connection, fetch_max_uid
import config

logger = logging.getLogger(__name__)

WAITING_CREDENTIALS = 1
WAITING_BROADCAST = 2
WAITING_USER_ID = 3
WAITING_USER_MESSAGE = 4
WAITING_SUPPORT = 5

START_TEXT = """👋 Привет! Я пересылаю письма с почты МГТУ прямо в Telegram.

<b>Команды:</b>
/login — войти в аккаунт и начать пересылку писем
/logout — выйти из аккаунта и прекратить пересылку писем
/support — написать разработчику
/about — о боте
/help — список команд"""

HELP_TEXT = """<b>Команды:</b>

/login — войти в аккаунт и начать пересылку писем

/logout — выйти из аккаунта и прекратить пересылку писем

/support — написать разработчику (вопрос, жалоба, предложение)

/about — о боте

/help — это сообщение"""

ABOUT_TEXT = """<b>О боте</b>

Бот пересылает письма с почты МГТУ (<code>@student.bmstu.ru</code>) прямо в Telegram, уведомляя о новых непрочитанных письмах.

<b>Автор:</b> @chr_0x00000
<b>GitHub:</b> https://github.com/SwitchGetch/bmstu_mail_bot

<b>Конфиденциальность</b>

Бот хранит только логин и зашифрованный пароль, необходимые для подключения к почте. Шифрование выполняется алгоритмом AES-128 (Fernet) — без ключа, хранящегося отдельно от базы данных, пароль невозможно прочитать.

При выходе из аккаунта (/logout) все данные пользователя немедленно и безвозвратно удаляются из базы данных. Бот не собирает никакой другой информации и не передаёт данные третьим лицам."""

ADMIN_TEXT = """⚙️ <b>Админ панель</b>

/broadcast — отправить сообщение всем активным пользователям
/send — отправить сообщение конкретному пользователю
/users — список всех пользователей
/sync_usernames — синхронизировать юзернеймы из Telegram"""


def _is_admin(update: Update) -> bool:
    return update.effective_chat.id == config.ADMIN_CHAT_ID


async def _notify_admin(context, text: str) -> None:
    try:
        await context.bot.send_message(
            chat_id=config.ADMIN_CHAT_ID,
            text=text,
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass


# ── обычные команды ───────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(START_TEXT, parse_mode=ParseMode.HTML)


async def cmd_login(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    user = db.get_user(chat_id)

    if user and user["active"]:
        await update.message.reply_text(
            f"Ты уже вошёл как <code>{user['login']}</code>.\n"
            f"Чтобы сменить аккаунт — сначала выйди через /logout",
            parse_mode=ParseMode.HTML,
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "Введи логин (часть до <code>@student.bmstu.ru</code>) и пароль через пробел:",
        parse_mode=ParseMode.HTML,
    )
    return WAITING_CREDENTIALS


async def got_credentials(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    parts = update.message.text.strip().split(maxsplit=1)

    if len(parts) < 2:
        await update.message.reply_text(
            "Нужно ввести логин и пароль через пробел. Попробуй ещё раз:"
        )
        return WAITING_CREDENTIALS

    login, password = parts[0], parts[1]

    # Удаляем сообщение с паролем из истории чата
    try:
        await update.message.delete()
    except Exception:
        pass

    await context.bot.send_message(chat_id=chat_id, text="🔄 Проверяю данные...")

    ok, full_name = await asyncio.to_thread(test_connection, login, password)
    if not ok:
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"❌ Не удалось войти: {full_name}\nПопробуй ещё раз или нажми /login снова.",
        )
        return ConversationHandler.END

    username = update.effective_user.username
    db.save_user(chat_id, login, password, username, full_name)

    max_uid = await asyncio.to_thread(fetch_max_uid, login, password)
    if max_uid is not None:
        db.set_last_uid(chat_id, max_uid)

    await context.bot.send_message(
        chat_id=chat_id,
        text=f"✅ Выполнен вход в аккаунт <code>{login}</code>.\nНовые непрочитанные письма буду пересылать сюда.",
        parse_mode=ParseMode.HTML,
    )

    user_display = f"@{username}" if username else f"chat_id={chat_id}"
    await _notify_admin(context,
        f"🟢 <b>Новый пользователь</b>\n"
        f"Username: {user_display}\n"
        f"ФИО: {full_name or 'неизвестно'}\n"
        f"chat_id: <code>{chat_id}</code>\n"
        f"Логин: <code>{login}</code>"
    )

    return ConversationHandler.END


async def cmd_logout(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    user = db.get_user(chat_id)
    if not user or not user["active"]:
        await update.message.reply_text("Ты ещё не вошёл в аккаунт. Используй /login")
        return

    username = f"@{user['username']}" if user["username"] else f"chat_id={chat_id}"
    login = user["login"]
    full_name = user["full_name"] or "неизвестно"

    db.set_active(chat_id, False)
    await update.message.reply_text(
        "👋 Пересылка остановлена.\n"
        "Чтобы войти снова — используй /login"
    )

    await _notify_admin(context,
        f"🔴 <b>Пользователь вышел</b>\n"
        f"Username: {username}\n"
        f"ФИО: {full_name}\n"
        f"chat_id: <code>{chat_id}</code>\n"
        f"Логин: <code>{login}</code>"
    )


async def cmd_about(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        ABOUT_TEXT,
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


# ── /support ──────────────────────────────────────────────────────────────────

async def cmd_support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text(
        "Напиши своё сообщение (вопрос, жалоба или предложение) — я передам его разработчику:"
    )
    return WAITING_SUPPORT


async def got_support_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    username = update.effective_user.username
    user_display = f"@{username}" if username else f"chat_id={chat_id}"

    await _notify_admin(context,
        f"📩 <b>Сообщение от пользователя</b>\n"
        f"От: {user_display} (chat_id: <code>{chat_id}</code>)\n\n"
        f"{html.escape(update.message.text)}"
    )
    await update.message.reply_text("✅ Сообщение отправлено разработчику.")
    return ConversationHandler.END


# ── /admin ────────────────────────────────────────────────────────────────────

async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    await update.message.reply_text(ADMIN_TEXT, parse_mode=ParseMode.HTML)


async def cmd_users(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    all_users = db.get_all_users()
    active_users = [u for u in all_users if u["active"]]
    if not all_users:
        await update.message.reply_text("Нет пользователей.")
        return

    lines = [f"Активных: {len(active_users)} / Всего: {len(all_users)}", ""]
    for u in all_users:
        username = f"@{u['username']}" if u["username"] else "—"
        full_name = u["full_name"] or "—"
        lines.append(
            f"chat_id: {u['chat_id']}\n"
            f"Username: {username}\n"
            f"ФИО: {full_name}\n"
            f"Логин: {u['login']}\n"
            f"Активный: {u['active']}\n"
        )

    import io
    file = io.BytesIO("\n".join(lines).encode("utf-8"))
    file.name = "users.txt"
    await update.message.reply_document(document=file, filename="users.txt")


async def cmd_sync_usernames(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        return
    users = db.get_all_users()
    updated = 0
    failed = 0
    for u in users:
        try:
            chat = await context.bot.get_chat(u["chat_id"])
            username = chat.username
            with db._connect() as conn:
                conn.execute(
                    "UPDATE users SET username = ? WHERE chat_id = ?",
                    (username, u["chat_id"])
                )
            updated += 1
        except Exception:
            failed += 1
    await update.message.reply_text(
        f"✅ Синхронизация завершена.\nОбновлено: {updated}, ошибок: {failed}"
    )


async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_admin(update):
        return ConversationHandler.END
    await update.message.reply_text("Введи сообщение для рассылки всем активным пользователям:")
    return WAITING_BROADCAST


async def got_broadcast_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    users = db.get_active_users()
    text = update.message.text
    success = 0
    failed = 0

    for user in users:
        try:
            await context.bot.send_message(chat_id=user["chat_id"], text=text)
            success += 1
        except Exception:
            failed += 1

    try:
        await context.bot.send_message(chat_id=config.ADMIN_CHAT_ID, text=text)
    except Exception:
        pass

    await update.message.reply_text(
        f"✅ Рассылка завершена.\nОтправлено: {success}, ошибок: {failed}"
    )
    return ConversationHandler.END


async def cmd_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_admin(update):
        return ConversationHandler.END
    await update.message.reply_text("Введи chat_id пользователя:")
    return WAITING_USER_ID


async def got_user_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        chat_id = int(update.message.text.strip())
        user = db.get_user(chat_id)
        if not user:
            await update.message.reply_text("Пользователь не найден. Попробуй ещё раз:")
            return WAITING_USER_ID
        context.user_data["target_chat_id"] = chat_id
        await update.message.reply_text(
            f"Введи сообщение для пользователя <code>{chat_id}</code>:",
            parse_mode=ParseMode.HTML
        )
        return WAITING_USER_MESSAGE
    except ValueError:
        await update.message.reply_text("Некорректный chat_id. Введи число:")
        return WAITING_USER_ID


async def got_user_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    target = context.user_data.get("target_chat_id")
    try:
        await context.bot.send_message(chat_id=target, text=update.message.text)
        await update.message.reply_text("✅ Сообщение отправлено.")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}")
    return ConversationHandler.END


# ── /cancel ───────────────────────────────────────────────────────────────────

async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("❌ Действие отменено.")
    return ConversationHandler.END


# ── сборка хендлеров ──────────────────────────────────────────────────────────

def build_login_conversation() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("login", cmd_login)],
        states={
            WAITING_CREDENTIALS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_credentials)
            ],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
    )


def build_support_conversation() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("support", cmd_support)],
        states={
            WAITING_SUPPORT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_support_message)
            ],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
    )


def build_broadcast_conversation() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("broadcast", cmd_broadcast)],
        states={
            WAITING_BROADCAST: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_broadcast_message)
            ],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
    )


def build_send_conversation() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("send", cmd_send)],
        states={
            WAITING_USER_ID: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_user_id)
            ],
            WAITING_USER_MESSAGE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_user_message)
            ],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
    )