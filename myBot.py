import logging
from bot.bot import Bot
from config import BOT_TOKEN, API_URL
from database import init_db
from handlers import register_handlers
from scheduler import init_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)

log = logging.getLogger(__name__)

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN не задан. Заполните файл .env")

bot_kwargs = {"token": BOT_TOKEN, "is_myteam": True}
if API_URL:
    bot_kwargs["api_url_base"] = API_URL

bot = Bot(**bot_kwargs)

init_db()
register_handlers(bot)
init_scheduler(bot)

log.info("Бот рассылок запущен. Отправьте /help для списка команд.")
bot.start_polling()
bot.idle()

stop_scheduler()
