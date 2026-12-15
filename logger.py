import json
import hashlib
import os
from datetime import datetime

LOG_FILE = "logs.jsonl"
GENESIS_HASH = "0" * 64

def get_last_hash():
    if not os.path.exists(LOG_FILE):
        return GENESIS_HASH
    with open(LOG_FILE, "r", encoding="utf-8") as f:
        lines = [l.strip() for l in f if l.strip()]
    if not lines:
        return GENESIS_HASH
    try:
        last_record = json.loads(lines[-1])
        return last_record["hash"]
    except Exception:
        return GENESIS_HASH

def calculate_hash(record: dict) -> str:
    record_copy = record.copy()
    record_copy.pop("hash", None)
    raw = json.dumps(record_copy, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def log_event(category: str, action: str, case_id: str = "case_1", response_time: float = 0.0) -> str:
    """F5 + F6: запись события без персональных данных и с SHA-256 хэш-цепочкой."""
    record = {
        "timestamp": datetime.now().isoformat(),
        "case_id": case_id,
        "category": category,
        "action": action,
        "response_time_sec": round(response_time, 2),
        "prev_hash": get_last_hash()
    }
    record["hash"] = calculate_hash(record)
    line = json.dumps(record, ensure_ascii=False)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    return line
