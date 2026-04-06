import json
import logging
from datetime import datetime

from bot.handler import CommandHandler, MessageHandler, BotButtonCommandHandler
from bot.filter import Filter

from config import ADMIN_IDS
from database import (
    create_broadcast, get_broadcast, get_all_broadcasts,
    cancel_broadcast, get_departments, count_users, mark_responded
)
from broadcaster import send_broadcast
from scheduler import schedule_broadcast, schedule_recurring_broadcast, cancel_scheduled
from ldap_sync import sync_users
from csv_import import import_from_string
from reports import format_stats, format_list

log = logging.getLogger(__name__)

_dialog_state = {}

DATETIME_FORMATS = ["%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M", "%d.%m.%Y"]

DAY_MAP = {"пн": "mon", "вт": "tue", "ср": "wed", "чт": "thu", "пт": "fri", "сб": "sat", "вс": "sun"}
DAY_MAP_REVERSE = {v: k for k, v in DAY_MAP.items()}


def _format_recurrence(rec):
    t = f"{rec['hour']:02d}:{rec['minute']:02d}"
    if rec["type"] == "daily":
        return f"ежедневно в {t}"
    if rec["type"] == "weekly":
        days = ", ".join(DAY_MAP_REVERSE.get(d, d) for d in rec["days"].split(","))
        return f"еженедельно ({days}) в {t}"
    if rec["type"] == "monthly":
        return f"ежемесячно {rec['day']}-го числа в {t}"
    return str(rec)


def _parse_recurrence_time(rec_type, text):
    parts = text.strip().split()
    try:
        if rec_type == "daily":
            h, m = map(int, parts[0].split(":"))
            return {"type": "daily", "hour": h, "minute": m}
        if rec_type == "weekly":
            days_raw, time_str = parts[0], parts[1]
            days = ",".join(DAY_MAP[d.strip().lower()] for d in days_raw.split(","))
            h, m = map(int, time_str.split(":"))
            return {"type": "weekly", "days": days, "hour": h, "minute": m}
        if rec_type == "monthly":
            day, time_str = int(parts[0]), parts[1]
            h, m = map(int, time_str.split(":"))
            return {"type": "monthly", "day": day, "hour": h, "minute": m}
    except Exception:
        return None

HELP_TEXT = (
    "Доступные команды:\n"
    "/sync — синхронизация пользователей из LDAP\n"
    "/import — загрузить пользователей из CSV файла\n"
    "/broadcast — создать новую рассылку\n"
    "/send <id> — отправить рассылку немедленно\n"
    "/schedule <id> <дата время> — запланировать рассылку\n"
    "/cancel <id> — отменить рассылку\n"
    "/stats [id] — отчёт по рассылке\n"
    "/list — список рассылок\n\n"
    "В шаблоне можно использовать:\n"
    "$first_name $last_name $department $full_name $dear $respected"
)


def _is_admin(user_id):
    return user_id in ADMIN_IDS


def _admin_only(func):
    def wrapper(bot, event):
        if not _is_admin(event.from_chat):
            bot.send_text(chat_id=event.from_chat, text="Нет доступа.")
            return
        func(bot, event)
    return wrapper


@_admin_only
def _cmd_sync(bot, event):
    bot.send_text(chat_id=event.from_chat, text="🔄 Синхронизирую пользователей из LDAP...")
    try:
        updated, total = sync_users()
        bot.send_text(
            chat_id=event.from_chat,
            text=f"✅ Готово. Обновлено: {updated}, всего в базе: {total}"
        )
    except Exception as e:
        bot.send_text(chat_id=event.from_chat, text=f"❌ Ошибка LDAP: {e}")


@_admin_only
def _cmd_broadcast(bot, event):
    user_id = event.from_chat
    _dialog_state[user_id] = {"step": "await_template"}
    bot.send_text(
        chat_id=user_id,
        text=(
            "📝 Введите текст рассылки.\n\n"
            "Доступные переменные: $first_name $last_name $department $full_name $dear $respected\n\n"
            "Пример:\n$dear $first_name, приглашаем вас на корпоративное мероприятие!"
        )
    )


def _handle_dialog(bot, event):
    user_id = event.from_chat
    state = _dialog_state.get(user_id)
    if not state:
        return False

    step = state["step"]
    text = event.text.strip()

    if step == "await_template":
        state["template"] = text
        state["step"] = "await_segment"
        departments = get_departments()
        dept_list = "\n".join(f"  • {d}" for d in departments) if departments else "  (нет данных)"
        bot.send_text(
            chat_id=user_id,
            text=(
                "👥 Кому отправить?\n\n"
                "1 — всем пользователям\n"
                f"2 — по отделу (доступны:\n{dept_list})\n"
                "3 — по группе LDAP\n\n"
                "Введите 1, 2 или 3:"
            )
        )
        return True

    if step == "await_segment":
        if text == "1":
            state["segment"] = {"type": "all"}
            _ask_timing(bot, user_id, state)
        elif text == "2":
            state["step"] = "await_department"
            bot.send_text(chat_id=user_id, text="Введите название отдела:")
        elif text == "3":
            state["step"] = "await_group"
            bot.send_text(chat_id=user_id, text="Введите название группы LDAP:")
        else:
            bot.send_text(chat_id=user_id, text="Введите 1, 2 или 3.")
        return True

    if step == "await_department":
        state["segment"] = {"type": "department", "value": text}
        _ask_timing(bot, user_id, state)
        return True

    if step == "await_group":
        state["segment"] = {"type": "group", "value": text}
        _ask_timing(bot, user_id, state)
        return True

    if step == "await_timing":
        if text == "1":
            _confirm_broadcast(bot, user_id, state, scheduled_at=None)
        elif text == "2":
            state["step"] = "await_datetime"
            bot.send_text(
                chat_id=user_id,
                text="Введите дату и время в формате ДД.ММ.ГГГГ ЧЧ:ММ\nНапример: 01.05.2026 10:00"
            )
        elif text == "3":
            state["step"] = "await_recurrence"
            bot.send_text(
                chat_id=user_id,
                text="🔁 Выберите периодичность:\n\n1 — ежедневно\n2 — еженедельно\n3 — ежемесячно\n\nВведите 1, 2 или 3:"
            )
        else:
            bot.send_text(chat_id=user_id, text="Введите 1, 2 или 3.")
        return True

    if step == "await_recurrence":
        if text == "1":
            state["recurrence_type"] = "daily"
            state["step"] = "await_recurrence_time"
            bot.send_text(chat_id=user_id, text="Введите время отправки в формате ЧЧ:ММ\nНапример: 09:00")
        elif text == "2":
            state["recurrence_type"] = "weekly"
            state["step"] = "await_recurrence_time"
            bot.send_text(
                chat_id=user_id,
                text="Введите дни недели и время через пробел.\nДни: пн вт ср чт пт сб вс (через запятую)\n\nНапример: пн,ср,пт 09:00"
            )
        elif text == "3":
            state["recurrence_type"] = "monthly"
            state["step"] = "await_recurrence_time"
            bot.send_text(chat_id=user_id, text="Введите число месяца и время через пробел.\nНапример: 15 09:00")
        else:
            bot.send_text(chat_id=user_id, text="Введите 1, 2 или 3.")
        return True

    if step == "await_recurrence_time":
        rec = _parse_recurrence_time(state["recurrence_type"], text)
        if not rec:
            bot.send_text(chat_id=user_id, text="Не могу распознать формат. Попробуйте ещё раз.")
            return True
        state["recurrence"] = rec
        _confirm_broadcast(bot, user_id, state, scheduled_at=None)
        return True

    if step == "await_datetime":
        dt = _parse_datetime(text)
        if not dt:
            bot.send_text(
                chat_id=user_id,
                text="Не могу распознать дату. Используйте формат: ДД.ММ.ГГГГ ЧЧ:ММ"
            )
            return True
        _confirm_broadcast(bot, user_id, state, scheduled_at=dt)
        return True

    if step == "await_confirm":
        if text.lower() in ("да", "yes", "1", "+"):
            recurrence = state.get("recurrence")
            broadcast_id = create_broadcast(
                template=state["template"],
                segment=state["segment"],
                created_by=user_id,
                scheduled_at=state.get("scheduled_at").isoformat() if state.get("scheduled_at") else None,
                recurrence=recurrence,
            )
            if recurrence:
                schedule_recurring_broadcast(broadcast_id, recurrence)
                bot.send_text(
                    chat_id=user_id,
                    text=f"✅ Рассылка #{broadcast_id} запланирована: {_format_recurrence(recurrence)}"
                )
            elif state.get("scheduled_at"):
                schedule_broadcast(broadcast_id, state["scheduled_at"])
                bot.send_text(
                    chat_id=user_id,
                    text=f"✅ Рассылка #{broadcast_id} запланирована на {state['scheduled_at'].strftime('%d.%m.%Y %H:%M')}"
                )
            else:
                bot.send_text(chat_id=user_id, text=f"✅ Рассылка #{broadcast_id} сохранена. Используйте /send {broadcast_id} для отправки.")
            del _dialog_state[user_id]
        elif text.lower() in ("нет", "no", "0", "-"):
            del _dialog_state[user_id]
            bot.send_text(chat_id=user_id, text="Отменено.")
        else:
            bot.send_text(chat_id=user_id, text="Введите «да» или «нет».")
        return True

    return False


def _ask_timing(bot, user_id, state):
    state["step"] = "await_timing"
    bot.send_text(
        chat_id=user_id,
        text="⏱ Когда отправить?\n\n1 — сохранить черновик\n2 — запланировать на дату\n3 — повторяющаяся рассылка\n\nВведите 1, 2 или 3:"
    )


def _confirm_broadcast(bot, user_id, state, scheduled_at):
    state["scheduled_at"] = scheduled_at
    state["step"] = "await_confirm"

    seg = state["segment"]
    seg_label = {
        "all": "все пользователи",
        "department": f"отдел: {seg.get('value', '')}",
        "group": f"группа: {seg.get('value', '')}",
    }.get(seg["type"], seg["type"])

    recurrence = state.get("recurrence")
    if recurrence:
        timing = f"🔁 {_format_recurrence(recurrence)}"
    elif scheduled_at:
        timing = scheduled_at.strftime("%d.%m.%Y %H:%M")
    else:
        timing = "черновик"
    preview = state["template"][:100]
    if len(state["template"]) > 100:
        preview += "..."

    bot.send_text(
        chat_id=user_id,
        text=(
            f"📋 Подтвердите рассылку:\n\n"
            f"Текст: {preview}\n"
            f"Получатели: {seg_label}\n"
            f"Время: {timing}\n\n"
            f"Отправить? (да/нет)"
        )
    )


def _parse_datetime(text):
    for fmt in DATETIME_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


@_admin_only
def _cmd_send(bot, event):
    parts = event.text.strip().split()
    if len(parts) < 2 or not parts[1].isdigit():
        bot.send_text(chat_id=event.from_chat, text="Использование: /send <id>")
        return
    broadcast_id = int(parts[1])
    bc = get_broadcast(broadcast_id)
    if not bc:
        bot.send_text(chat_id=event.from_chat, text=f"Рассылка #{broadcast_id} не найдена.")
        return
    if bc["status"] not in ("draft", "scheduled"):
        bot.send_text(
            chat_id=event.from_chat,
            text=f"Нельзя отправить рассылку со статусом «{bc['status']}»."
        )
        return
    bot.send_text(chat_id=event.from_chat, text=f"📤 Запускаю рассылку #{broadcast_id}...")
    send_broadcast(bot, broadcast_id)


@_admin_only
def _cmd_schedule(bot, event):
    parts = event.text.strip().split(None, 2)
    if len(parts) < 3 or not parts[1].isdigit():
        bot.send_text(
            chat_id=event.from_chat,
            text="Использование: /schedule <id> <дата время>\nПример: /schedule 5 01.05.2026 10:00"
        )
        return
    broadcast_id = int(parts[1])
    dt = _parse_datetime(parts[2])
    if not dt:
        bot.send_text(chat_id=event.from_chat, text="Неверный формат даты. Используйте: ДД.ММ.ГГГГ ЧЧ:ММ")
        return
    bc = get_broadcast(broadcast_id)
    if not bc:
        bot.send_text(chat_id=event.from_chat, text=f"Рассылка #{broadcast_id} не найдена.")
        return
    schedule_broadcast(broadcast_id, dt)
    from database import update_broadcast_status
    update_broadcast_status(broadcast_id, "scheduled")
    bot.send_text(
        chat_id=event.from_chat,
        text=f"✅ Рассылка #{broadcast_id} запланирована на {dt.strftime('%d.%m.%Y %H:%M')}"
    )


@_admin_only
def _cmd_cancel(bot, event):
    parts = event.text.strip().split()
    if len(parts) < 2 or not parts[1].isdigit():
        bot.send_text(chat_id=event.from_chat, text="Использование: /cancel <id>")
        return
    broadcast_id = int(parts[1])
    cancel_scheduled(broadcast_id)
    cancel_broadcast(broadcast_id)
    bot.send_text(chat_id=event.from_chat, text=f"❌ Рассылка #{broadcast_id} отменена.")


@_admin_only
def _cmd_stats(bot, event):
    parts = event.text.strip().split()
    if len(parts) >= 2 and parts[1].isdigit():
        broadcast_id = int(parts[1])
    else:
        broadcasts = get_all_broadcasts()
        if not broadcasts:
            bot.send_text(chat_id=event.from_chat, text="Рассылок пока нет.")
            return
        broadcast_id = broadcasts[0]["id"]
    bot.send_text(chat_id=event.from_chat, text=format_stats(broadcast_id))


@_admin_only
def _cmd_list(bot, event):
    bot.send_text(chat_id=event.from_chat, text=format_list())


def _cmd_whoami(bot, event):
    bot.send_text(
        chat_id=event.from_chat,
        text=f"Твой chatId: {event.from_chat}"
    )


@_admin_only
def _cmd_help(bot, event):
    bot.send_text(chat_id=event.from_chat, text=HELP_TEXT)


CSV_EXAMPLE = (
    "user_id,first_name,last_name,gender,department,groups\n"
    "ivan@company.ru,Иван,Петров,m,IT,\"Admins,Developers\"\n"
    "maria@company.ru,Мария,Сидорова,f,HR,"
)

@_admin_only
def _cmd_import(bot, event):
    user_id = event.from_chat
    _dialog_state[user_id] = {"step": "await_csv_file"}
    bot.send_text(
        chat_id=user_id,
        text=(
            "📎 Пришлите CSV файл с пользователями.\n\n"
            "Обязательные колонки: user_id, first_name\n"
            "Необязательные: last_name, gender (m/f), department, groups\n\n"
            "Пример содержимого файла:\n"
            f"{CSV_EXAMPLE}"
        )
    )


def _handle_csv_file(bot, event):
    user_id = event.from_chat
    if not _is_admin(user_id):
        return False
    state = _dialog_state.get(user_id)
    if not state or state.get("step") != "await_csv_file":
        return False

    parts = event.data.get("parts", [])
    file_part = next((p for p in parts if p.get("type") == "file"), None)
    if not file_part:
        return False

    payload = file_part.get("payload", {})
    file_url = payload.get("url")
    file_id = payload.get("fileId")
    filename = payload.get("fileName", "")

    if not file_url and file_id:
        try:
            info = bot.get_file_info(file_id).json()
            file_url = info.get("url") or (info.get("fileInfo") or {}).get("url")
        except Exception as e:
            log.warning("get_file_info failed: %s", e)

    if not file_url:
        bot.send_text(
            chat_id=user_id,
            text=f"❌ Не удалось получить ссылку на файл. fileId={file_id}, payload={payload}"
        )
        del _dialog_state[user_id]
        return True

    if filename and not filename.lower().endswith(".csv"):
        bot.send_text(chat_id=user_id, text="❌ Пожалуйста, пришлите файл в формате .csv")
        return True

    bot.send_text(chat_id=user_id, text="⏳ Обрабатываю файл...")
    try:
        import requests
        from config import BOT_TOKEN
        resp = requests.get(file_url, params={"token": BOT_TOKEN}, timeout=30)
        resp.raise_for_status()
        content = resp.content.decode("utf-8-sig")
    except Exception as e:
        bot.send_text(chat_id=user_id, text=f"❌ Ошибка скачивания файла: {e}")
        del _dialog_state[user_id]
        return True

    try:
        imported, errors = import_from_string(content)
        from database import count_users
        total = count_users()
        msg = f"✅ Импортировано: {imported}, всего в базе: {total}"
        if errors:
            msg += f"\n\n⚠ Предупреждения ({len(errors)}):\n" + "\n".join(errors[:10])
            if len(errors) > 10:
                msg += f"\n...и ещё {len(errors) - 10}"
        bot.send_text(chat_id=user_id, text=msg)
    except Exception as e:
        bot.send_text(chat_id=user_id, text=f"❌ Ошибка при разборе CSV: {e}")

    del _dialog_state[user_id]
    return True


def _handle_user_response(bot, event):
    user_id = event.from_chat

    if _handle_csv_file(bot, event):
        return

    if user_id in _dialog_state and _is_admin(user_id):
        if _handle_dialog(bot, event):
            return

    if not _is_admin(user_id):
        from database import get_all_broadcasts
        active = [b for b in get_all_broadcasts() if b["status"] in ("sending", "done")]
        if active:
            mark_responded(active[0]["id"], user_id)


def register_handlers(bot):
    bot.dispatcher.add_handler(CommandHandler(command="whoami",    callback=_cmd_whoami))
    bot.dispatcher.add_handler(CommandHandler(command="sync",      callback=_cmd_sync))
    bot.dispatcher.add_handler(CommandHandler(command="import",    callback=_cmd_import))
    bot.dispatcher.add_handler(CommandHandler(command="broadcast", callback=_cmd_broadcast))
    bot.dispatcher.add_handler(CommandHandler(command="send",      callback=_cmd_send))
    bot.dispatcher.add_handler(CommandHandler(command="schedule",  callback=_cmd_schedule))
    bot.dispatcher.add_handler(CommandHandler(command="cancel",    callback=_cmd_cancel))
    bot.dispatcher.add_handler(CommandHandler(command="stats",     callback=_cmd_stats))
    bot.dispatcher.add_handler(CommandHandler(command="list",      callback=_cmd_list))
    bot.dispatcher.add_handler(CommandHandler(command="help",      callback=_cmd_help))
    bot.dispatcher.add_handler(MessageHandler(callback=_handle_user_response, filters=Filter.text | Filter.file))
