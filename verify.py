import json
import hashlib
import os

LOG_FILE = "logs.jsonl"
GENESIS_HASH = "0" * 64


def compute_hash(record_without_hash: dict) -> str:
    """Повторно считает SHA-256 тела записи без 'hash'."""
    payload = json.dumps(record_without_hash, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_logs() -> bool:
    """
    F6: проверяет, что каждая запись журнала имеет корректный prev_hash
    и что её hash совпадает с пересчитанным.
    Если файла ещё нет — считаем, что нарушений нет (0 записей).
    """
    if not os.path.exists(LOG_FILE):
        print("[ИНФО] Файл журнала ещё не создан (0 записей). Целостность не нарушена.")
        return True

    expected_prev_hash = GENESIS_HASH
    line_number = 0

    with open(LOG_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            line_number += 1
            try:
                record = json.loads(line)
            except json.JSONDecodeError as e:
                print(f"[ОШИБКА] Строка {line_number}: повреждён JSON ({e}).")
                return False

            if "hash" not in record or "prev_hash" not in record:
                print(f"[ОШИБКА] Строка {line_number}: отсутствуют поля хэш-цепочки.")
                return False

            if record["prev_hash"] != expected_prev_hash:
                print(f"[НАРУШЕНИЕ ЦЕЛОСТНОСТИ] Строка {line_number}: не совпадает prev_hash.")
                return False

            recorded_hash = record["hash"]
            body = {k: v for k, v in record.items() if k != "hash"}
            actual_hash = compute_hash(body)

            if recorded_hash != actual_hash:
                print(f"[НАРУШЕНИЕ ЦЕЛОСТНОСТИ] Строка {line_number}: содержимое изменено.")
                return False

            expected_prev_hash = recorded_hash

    if line_number == 0:
        print("[ИНФО] Файл журнала пуст (0 записей). Нарушений нет.")
        return True

    print(f"[OK] Целостность журнала подтверждена. Проверено записей: {line_number}.")
    return True


if __name__ == "__main__":
    verify_logs()
