import hashlib
import json
import os

LOG_FILE = "logs.jsonl"
GENESIS_HASH = "0" * 64


def compute_hash(record_without_hash: dict) -> str:
    """Вычисляет детерминированный SHA-256 хэш словаря без поля hash."""
    payload = json.dumps(record_without_hash, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_logs(filepath: str = LOG_FILE) -> bool:
    if not os.path.exists(filepath):
        print(f"[ОШИБКА] Файл журнала '{filepath}' не найден.")
        return False

    expected_prev_hash = GENESIS_HASH
    line_number = 0

    with open(filepath, "r", encoding="utf-8") as f:
        for raw_line in f:
            raw_line = raw_line.strip()
            if not raw_line:
                continue

            line_number += 1
            try:
                record = json.loads(raw_line)
            except json.JSONDecodeError as e:
                print(f"[ОШИБКА] Строка {line_number}: повреждён формат JSON ({e}).")
                return False

            if "hash" not in record or "prev_hash" not in record:
                print(f"[ОШИБКА] Строка {line_number}: отсутствуют обязательные поля хэш-цепочки.")
                return False

            if record["prev_hash"] != expected_prev_hash:
                print(
                    f"[НАРУШЕНИЕ ЦЕЛОСТНОСТИ] Строка {line_number}: "
                    f"ожидался prev_hash={expected_prev_hash[:12]}..., "
                    f"получен {record['prev_hash'][:12]}..."
                )
                return False

            recorded_hash = record["hash"]
            record_body = {k: v for k, v in record.items() if k != "hash"}
            actual_hash = compute_hash(record_body)

            if recorded_hash != actual_hash:
                print(
                    f"[НАРУШЕНИЕ ЦЕЛОСТНОСТИ] Строка {line_number}: "
                    f"содержимое записи было изменено (хэш не совпадает)."
                )
                return False

            expected_prev_hash = recorded_hash

    if line_number == 0:
        print("[ИНФО] Файл журнала пуст (0 записей). Целостность не нарушена.")
        return True

    print(f"[OK] Целостность журнала подтверждена. Проверено записей: {line_number}.")
    return True


if __name__ == "__main__":
    verify_logs()

