import json
import hashlib
import os

LOG_FILE = "logs.jsonl"
GENESIS_HASH = "0" * 64

def compute_hash(record_without_hash: dict) -> str:
    payload = json.dumps(record_without_hash, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

def verify_logs():
    if not os.path.exists(LOG_FILE):
        print("Файл журнала не найден.")
        return

    expected_prev_hash = GENESIS_HASH
    line_number = 0

    with open(LOG_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            line_number += 1
            record = json.loads(line)
            
            if record["prev_hash"] != expected_prev_hash:
                print(f"[ОШИБКА] Нарушена целостность на строке {line_number} (prev_hash).")
                return
            
            actual_hash = compute_hash({k: v for k, v in record.items() if k != "hash"})
            if record["hash"] != actual_hash:
                print(f"[ОШИБКА] Нарушена целостность на строке {line_number} (hash изменен).")
                return
                
            expected_prev_hash = record["hash"]

    print(f"[OK] Целостность журнала подтверждена. Проверено записей: {line_number}.")

if __name__ == "__main__":
    verify_logs()
