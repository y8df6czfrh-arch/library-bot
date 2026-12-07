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
        lines = f.readlines()
    if not lines:
        return GENESIS_HASH
    last_record = json.loads(lines[-1].strip())
    return last_record["hash"]

def calculate_hash(record: dict) -> str:
    record_copy = record.copy()
    record_copy.pop("hash", None)
    raw = json.dumps(record_copy, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

# Добавили параметр response_time
def log_event(category: str, action: str, case_id: str, response_time: float = 0.0):
    record = {
        "timestamp": datetime.now().isoformat(),
        "case_id": case_id,
        "category": category,
        "action": action,
        "response_time_sec": response_time, # Записываем время
        "prev_hash": get_last_hash()
    }
    record["hash"] = calculate_hash(record)
    
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
