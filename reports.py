from database import get_broadcast, get_broadcast_stats, get_all_broadcasts


def format_stats(broadcast_id):
    bc = get_broadcast(broadcast_id)
    if not bc:
        return f"Рассылка #{broadcast_id} не найдена."

    stats = get_broadcast_stats(broadcast_id)
    total = stats["total"]
    sent = stats["sent"]
    errors = stats["errors"]
    responded = stats["responded"]

    sent_pct = f"{sent / total * 100:.1f}%" if total else "—"
    resp_pct = f"{responded / total * 100:.1f}%" if total else "—"

    scheduled_at = bc.get("scheduled_at") or "—"
    created_at = bc.get("created_at") or "—"
    time_str = scheduled_at if scheduled_at != "—" else created_at

    import json
    segment = json.loads(bc["segment"]) if isinstance(bc["segment"], str) else bc["segment"]
    seg_type = segment.get("type", "all")
    seg_label = {
        "all": "все пользователи",
        "department": f"отдел: {segment.get('value', '')}",
        "group": f"группа: {segment.get('value', '')}",
    }.get(seg_type, seg_type)

    status_emoji = {
        "draft": "📝",
        "scheduled": "⏰",
        "recurring": "🔁",
        "sending": "📤",
        "done": "✅",
        "cancelled": "❌",
    }.get(bc["status"], "❓")

    return (
        f"📊 Рассылка #{broadcast_id} {status_emoji}\n"
        f"📅 Время: {time_str}\n"
        f"🎯 Сегмент: {seg_label}\n"
        f"👥 Всего получателей: {total}\n"
        f"✅ Отправлено: {sent} ({sent_pct})\n"
        f"❌ Ошибок: {errors}\n"
        f"💬 Ответили: {responded} ({resp_pct})"
    )


def format_list():
    broadcasts = get_all_broadcasts()
    if not broadcasts:
        return "Рассылок пока нет."

    status_emoji = {
        "draft": "📝",
        "scheduled": "⏰",
        "recurring": "🔁",
        "sending": "📤",
        "done": "✅",
        "cancelled": "❌",
    }

    lines = ["📋 Последние рассылки:\n"]
    for bc in broadcasts:
        emoji = status_emoji.get(bc["status"], "❓")
        template_preview = bc["template"][:40].replace("\n", " ")
        if len(bc["template"]) > 40:
            template_preview += "..."
        lines.append(f"{emoji} #{bc['id']} [{bc['status']}] {template_preview}")

    return "\n".join(lines)
