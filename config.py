import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN: str = os.environ["BOT_TOKEN"]
FERNET_KEY: str = os.environ["FERNET_KEY"]
ADMIN_CHAT_ID: int = int(os.environ["ADMIN_CHAT_ID"])
CHECK_INTERVAL_MINUTES: int = int(os.getenv("CHECK_INTERVAL_MINUTES", "5"))