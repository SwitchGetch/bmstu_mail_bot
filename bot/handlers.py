import logging

from telegram import Update
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, MessageHandler, filters
from telegram.constants import ParseMode

import bot.database as db
from bot.mail_checker import test_connection

logger = logging.getLogger(__name__)

WAITING_CREDENTIALS = 1

START_TEXT = """👋 Привет! Я пересылаю письма с почты МГТУ прямо в Telegram.

<b>Команды:</b>
/login — войти в аккаунт и начать пересылку писем
/logout — выйти из аккаунта и прекратить пересылку писем
/about — о боте
/help — список команд"""

HELP_TEXT = """<b>Команды:</b>

/login — войти в аккаунт и начать пересылку писем

/logout — выйти из аккаунта и прекратить пересылку писем

/about — о боте

/help — это сообщение"""

ABOUT_TEXT = """<b>О боте</b>

Бот пересылает письма с почты МГТУ (<code>@student.bmstu.ru</code>) прямо в Telegram, уведомляя о новых непрочитанных письмах.

<b>Автор:</b> @chr_0x00000
<b>GitHub:</b> https://github.com/SwitchGetch/bmstu_mail_bot

<b>Конфиденциальность</b>

Бот хранит только логин и зашифрованный пароль, необходимые для подключения к почте. Шифрование выполняется алгоритмом AES-128 (Fernet) — без ключа, хранящегося отдельно от базы данных, пароль невозможно прочитать.

При выходе из аккаунта (/logout) все данные пользователя немедленно и безвозвратно удаляются из базы данных. Бот не собирает никакой другой информации и не передаёт данные третьим лицам."""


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

    await update.message.reply_text("🔄 Проверяю данные...")

    ok, err = test_connection(login, password)
    if not ok:
        await update.message.reply_text(
            f"❌ Не удалось войти: {err}\n"
            "Попробуй ещё раз или нажми /login снова."
        )
        return ConversationHandler.END

    db.save_user(chat_id, login, password)
    await update.message.reply_text(
        f"✅ Выполнен вход в аккаунт <code>{login}</code>.\nНовые непрочитанные письма буду пересылать сюда.",
        parse_mode=ParseMode.HTML,
    )
    return ConversationHandler.END


async def cmd_logout(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    user = db.get_user(chat_id)
    if not user or not user["active"]:
        await update.message.reply_text("Ты ещё не вошёл в аккаунт. Используй /login")
        return
    db.delete_user(chat_id)
    await update.message.reply_text(
        "👋 Пересылка остановлена, данные удалены.\n"
        "Чтобы войти снова — используй /login"
    )


async def cmd_about(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(ABOUT_TEXT, parse_mode=ParseMode.HTML)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


def build_login_conversation() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("login", cmd_login)],
        states={
            WAITING_CREDENTIALS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_credentials)
            ],
        },
        fallbacks=[],
    )