import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = [uid.strip() for uid in os.getenv("ADMIN_IDS", "").split(",") if uid.strip()]

LDAP_HOST = os.getenv("LDAP_HOST", "ldap://localhost")
LDAP_PORT = int(os.getenv("LDAP_PORT", "389"))
LDAP_USER = os.getenv("LDAP_USER", "")
LDAP_PASSWORD = os.getenv("LDAP_PASSWORD", "")
LDAP_BASE_DN = os.getenv("LDAP_BASE_DN", "")
LDAP_USER_FILTER = os.getenv("LDAP_USER_FILTER", "(objectClass=person)")

DB_PATH = os.getenv("DB_PATH", "bot.db")

API_URL = os.getenv("API_URL", None)
