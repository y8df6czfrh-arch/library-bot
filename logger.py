from os.path import exists
from json import loads, dumps
from hashlib import sha256
from datetime import datetime

logs = 'logs.jsonl'

def get_last_hash():
    if not exists(logs): return '0' * 64
    with open(logs, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    if not lines: return '0' * 64
    last_record = loads(lines[-1].strip())
    return last_record['hash']

def calculate_hash(record: dict):
    raw = dumps(record,sort_keys=True,ensure_ascii=False)
    return sha256(raw.encode('utf-8')).hexdigest()

def log_event(category: str,activity: str, action: str, case_id: str = 'case_1'):
    record = {'timestamp': datetime.now().isoformat(),
              'category': category,
              'action': action,
              'case_id': case_id,
              'activity': activity,
              'prev_hash': get_last_hash()
              }
    record['hash'] = calculate_hash(record)

    with open(logs, 'a', encoding='utf-8') as f:
        f.write(dumps(record,ensure_ascii=False) + '\n')


if __name__ == '__main__':
    log_event('вопрос по бз', 'режим работы', 'answered', 'test_1')
    log_event('жалоба', 'сломана розетка', 'escalated', 'test_2')
    print('Логи записаны')