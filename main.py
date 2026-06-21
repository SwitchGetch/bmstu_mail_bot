import logging

from telegram.ext import ApplicationBuilder, CommandHandler

import config
import bot.database as db
from bot.handlers import (
    build_login_conversation,
    build_support_conversation,
    build_broadcast_conversation,
    build_send_conversation,
    cmd_start, cmd_logout, cmd_about, cmd_help,
    cmd_admin, cmd_users, cmd_sync_usernames,
)
from bot.scheduler import start_scheduler

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def main() -> None:
    db.init_db()
    logger.info("База данных инициализирована")

    app = ApplicationBuilder().token(config.BOT_TOKEN).build()

    app.add_handler(build_login_conversation())
    app.add_handler(build_support_conversation())
    app.add_handler(build_broadcast_conversation())
    app.add_handler(build_send_conversation())

    app.add_handler(CommandHandler("start",          cmd_start))
    app.add_handler(CommandHandler("logout",         cmd_logout))
    app.add_handler(CommandHandler("about",          cmd_about))
    app.add_handler(CommandHandler("help",           cmd_help))
    app.add_handler(CommandHandler("admin",          cmd_admin))
    app.add_handler(CommandHandler("users",          cmd_users))
    app.add_handler(CommandHandler("sync_usernames", cmd_sync_usernames))

    async def on_startup(app_):
        start_scheduler(app_.bot)

    app.post_init = on_startup

    logger.info("Бот запускается…")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()