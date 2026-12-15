import json
import hashlib
import os
from datetime import datetime

LOG_FILE = "logs.jsonl"
GENESIS_HASH = "0" * 64


def get_last_hash():
    """Возвращает хэш последней записи журнала или начальный хэш, если журнал пуст/отсутствует."""
    if not os.path.exists(LOG_FILE):
        return GENESIS_HASH

    with open(LOG_FILE, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]

    if not lines:
        return GENESIS_HASH

    try:
        last_record = json.loads(lines[-1])
        return last_record["hash"]
    except Exception:
        return GENESIS_HASH


def calculate_hash(record: dict) -> str:
    """Считает SHA-256 от тела записи без поля 'hash' (стабильный порядок ключей)."""
    record_copy = record.copy()
    record_copy.pop("hash", None)
    raw = json.dumps(record_copy, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def log_event(category: str, action: str, case_id: str = "case_1", response_time: float = 0.0) -> str:
    """
    F5 + F6: добавляет запись в журнал без персональных данных
    и возвращает строку JSON (нужна для дублирования в Gist).
    """
    record = {
        "timestamp": datetime.now().isoformat(),
        "case_id": case_id,
        "category": category,
        "action": action,
        "response_time_sec": round(response_time, 2),
        "prev_hash": get_last_hash(),
    }
    record["hash"] = calculate_hash(record)

    line = json.dumps(record, ensure_ascii=False)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")

    return line
