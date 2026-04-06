import csv
import sys
import logging
from database import init_db, upsert_user, count_users

log = logging.getLogger(__name__)

REQUIRED_COLUMNS = {"user_id", "first_name"}


def import_from_file(filepath):
    imported = 0
    errors = []

    with open(filepath, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)

        if not reader.fieldnames:
            return 0, ["Файл пустой или не является CSV"]

        fieldnames = {name.strip().lower() for name in reader.fieldnames}
        missing = REQUIRED_COLUMNS - fieldnames
        if missing:
            return 0, [f"Отсутствуют обязательные колонки: {', '.join(missing)}"]

        for i, row in enumerate(reader, start=2):
            row = {k.strip().lower(): (v.strip() if v else "") for k, v in row.items()}

            user_id = row.get("user_id", "").strip()
            if not user_id:
                errors.append(f"Строка {i}: пустой user_id, пропущено")
                continue

            first_name = row.get("first_name", "")
            last_name = row.get("last_name", "")
            gender = row.get("gender", "").lower()
            if gender not in ("m", "f"):
                gender = ""
            department = row.get("department", "")

            groups_raw = row.get("groups", "")
            groups = [g.strip() for g in groups_raw.split(",") if g.strip()] if groups_raw else []

            try:
                upsert_user(user_id, first_name, last_name, gender, department, groups)
                imported += 1
            except Exception as e:
                errors.append(f"Строка {i} ({user_id}): {e}")

    return imported, errors


def import_from_string(content):
    import tempfile, os
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv",
                                     encoding="utf-8", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name
    try:
        return import_from_file(tmp_path)
    finally:
        os.unlink(tmp_path)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) < 2:
        print("Использование: python csv_import.py <путь_к_файлу.csv>")
        sys.exit(1)

    init_db()
    filepath = sys.argv[1]
    print(f"Импорт из {filepath}...")
    imported, errors = import_from_file(filepath)
    total = count_users()
    print(f"Импортировано: {imported}, ошибок: {len(errors)}, всего в базе: {total}")
    for err in errors:
        print(f"  ⚠ {err}")
