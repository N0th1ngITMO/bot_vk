import json
import logging
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.cron import CronTrigger

from database import get_scheduled_broadcasts, get_recurring_broadcasts, update_broadcast_status
from broadcaster import send_broadcast

log = logging.getLogger(__name__)

_scheduler = BackgroundScheduler()
_bot = None


def _run_broadcast(broadcast_id):
    log.info("Планировщик запускает рассылку #%d", broadcast_id)
    send_broadcast(_bot, broadcast_id)


def init_scheduler(bot):
    global _bot
    _bot = bot
    _scheduler.start()

    scheduled = get_scheduled_broadcasts()
    now = datetime.now()
    for bc in scheduled:
        scheduled_at = datetime.fromisoformat(bc["scheduled_at"])
        if scheduled_at <= now:
            log.warning("Рассылка #%d: время запуска прошло, запускаю сейчас", bc["id"])
            send_broadcast(bot, bc["id"])
        else:
            _add_date_job(bc["id"], scheduled_at)

    recurring = get_recurring_broadcasts()
    for bc in recurring:
        schedule_recurring_broadcast(bc["id"], bc["recurrence"])

    log.info(
        "Планировщик запущен, восстановлено %d одноразовых и %d повторяющихся рассылок",
        len(scheduled), len(recurring)
    )


def schedule_broadcast(broadcast_id, run_at):
    _add_date_job(broadcast_id, run_at)
    log.info("Рассылка #%d запланирована на %s", broadcast_id, run_at.isoformat())


def schedule_recurring_broadcast(broadcast_id, recurrence):
    trigger = _make_cron_trigger(recurrence)
    job_id = f"broadcast_{broadcast_id}"
    _scheduler.add_job(
        _run_broadcast,
        trigger=trigger,
        args=[broadcast_id],
        id=job_id,
        replace_existing=True,
    )
    log.info("Рассылка #%d добавлена как повторяющаяся", broadcast_id)


def _add_date_job(broadcast_id, run_at):
    job_id = f"broadcast_{broadcast_id}"
    _scheduler.add_job(
        _run_broadcast,
        trigger=DateTrigger(run_date=run_at),
        args=[broadcast_id],
        id=job_id,
        replace_existing=True,
    )


def _make_cron_trigger(recurrence):
    rec = json.loads(recurrence) if isinstance(recurrence, str) else recurrence
    hour = rec["hour"]
    minute = rec["minute"]
    if rec["type"] == "daily":
        return CronTrigger(hour=hour, minute=minute)
    elif rec["type"] == "weekly":
        return CronTrigger(day_of_week=rec["days"], hour=hour, minute=minute)
    elif rec["type"] == "monthly":
        return CronTrigger(day=rec["day"], hour=hour, minute=minute)
    raise ValueError(f"Неизвестный тип повторения: {rec['type']}")


def cancel_scheduled(broadcast_id):
    job_id = f"broadcast_{broadcast_id}"
    if _scheduler.get_job(job_id):
        _scheduler.remove_job(job_id)
        log.info("Рассылка #%d удалена из планировщика", broadcast_id)


def stop_scheduler():
    if _scheduler.running:
        _scheduler.shutdown()
