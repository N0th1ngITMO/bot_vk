import logging
from ldap3 import Server, Connection, ALL, SUBTREE
from config import LDAP_HOST, LDAP_PORT, LDAP_USER, LDAP_PASSWORD, LDAP_BASE_DN, LDAP_USER_FILTER
from database import upsert_user, count_users

log = logging.getLogger(__name__)

LDAP_ATTRS = ["uid", "givenName", "sn", "department", "memberOf", "gender", "mail"]


def _parse_attr(entry, attr):
    val = entry.get(attr)
    if val is None:
        return None
    if isinstance(val, list):
        return val[0] if val else None
    return val


def _parse_groups(entry):
    raw = entry.get("memberOf")
    if not raw:
        return []
    if isinstance(raw, str):
        raw = [raw]
    groups = []
    for dn in raw:
        for part in dn.split(","):
            if part.upper().startswith("CN="):
                groups.append(part[3:])
                break
    return groups


def sync_users():
    log.info("Начинаю синхронизацию с LDAP: %s", LDAP_HOST)
    try:
        server = Server(LDAP_HOST, port=LDAP_PORT, get_info=ALL)
        conn = Connection(server, user=LDAP_USER, password=LDAP_PASSWORD, auto_bind=True)
    except Exception as e:
        log.error("Ошибка подключения к LDAP: %s", e)
        raise

    conn.search(
        search_base=LDAP_BASE_DN,
        search_filter=LDAP_USER_FILTER,
        search_scope=SUBTREE,
        attributes=LDAP_ATTRS
    )

    count = 0
    for entry in conn.entries:
        attrs = {attr: entry[attr].value for attr in LDAP_ATTRS if attr in entry}

        user_id = _parse_attr(attrs, "uid") or _parse_attr(attrs, "mail")
        if not user_id:
            continue

        first_name = _parse_attr(attrs, "givenName") or ""
        last_name = _parse_attr(attrs, "sn") or ""
        gender = _parse_attr(attrs, "gender") or ""
        department = _parse_attr(attrs, "department") or ""
        groups = _parse_groups(attrs)

        upsert_user(
            user_id=str(user_id),
            first_name=str(first_name),
            last_name=str(last_name),
            gender=str(gender),
            department=str(department),
            groups=groups
        )
        count += 1

    conn.unbind()
    total = count_users()
    log.info("Синхронизация завершена: обновлено %d пользователей, всего в БД: %d", count, total)
    return count, total
