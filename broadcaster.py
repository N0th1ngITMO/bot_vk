import logging
import string
import time
from threading import Thread

from database import (
    get_broadcast, get_users_by_segment,
    update_broadcast_status, log_send
)

log = logging.getLogger(__name__)

SEND_DELAY = 0.1  # секунд между отправками


def _gender_word(gender, male, female, neutral=None):
    if gender == "m":
        return male
    if gender == "f":
        return female
    return neutral if neutral else male


def render_template(template, user):
    gender = user.get("gender", "")
    variables = {
        "first_name": user.get("first_name", ""),
        "last_name": user.get("last_name", ""),
        "department": user.get("department", ""),
        "full_name": f"{user.get('first_name', '')} {user.get('last_name', '')}".strip(),
        "dear": _gender_word(gender, "Уважаемый", "Уважаемая", "Уважаемый(-ая)"),
        "respected": _gender_word(gender, "уважаемый", "уважаемая", "уважаемый(-ая)"),
    }
    try:
        return string.Template(template).safe_substitute(variables)
    except Exception:
        return template


def _do_send(bot, broadcast_id):
    broadcast = get_broadcast(broadcast_id)
    if not broadcast:
        log.error("Рассылка #%d не найдена", broadcast_id)
        return

    update_broadcast_status(broadcast_id, "sending")
    users = get_users_by_segment(broadcast["segment"])
    log.info("Рассылка #%d: %d получателей", broadcast_id, len(users))

    sent = 0
    errors = 0
    for user in users:
        text = render_template(broadcast["template"], user)
        try:
            resp = bot.send_text(chat_id=user["user_id"], text=text)
            if resp and resp.json().get("ok"):
                log_send(broadcast_id, user["user_id"], "sent")
                sent += 1
            else:
                error_msg = str(resp.json()) if resp else "no response"
                log.warning("Ошибка отправки пользователю %s: %s", user["user_id"], error_msg)
                log_send(broadcast_id, user["user_id"], "error", error_msg)
                errors += 1
        except Exception as e:
            log_send(broadcast_id, user["user_id"], "error", str(e))
            errors += 1
            log.warning("Ошибка отправки пользователю %s: %s", user["user_id"], e)

        time.sleep(SEND_DELAY)

    final_status = "recurring" if broadcast.get("recurrence") else "done"
    update_broadcast_status(broadcast_id, final_status)
    log.info("Рассылка #%d завершена: отправлено %d, ошибок %d", broadcast_id, sent, errors)


def send_broadcast(bot, broadcast_id):
    t = Thread(target=_do_send, args=(bot, broadcast_id), daemon=True)
    t.start()
