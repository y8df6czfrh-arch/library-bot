import hashlib
import json
import os
from dotenv import load_dotenv
from openai import AsyncOpenAI
from logger import log_event

load_dotenv()

KB_FILE = "kb.json"
PROMPT_FILE = "prompt.txt"
PROMPT_EXAMPLE_FILE = "prompt.example.txt"

LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "nvidia/nemotron-3.5-lightning:free")

client = AsyncOpenAI(
    api_key=LLM_API_KEY,
    base_url=LLM_BASE_URL,
    timeout=20.0,
)


def load_kb() -> str:
    """Загружает базу знаний kb.json в виде компактной строки."""
    if not os.path.exists(KB_FILE):
        return "[]"
    with open(KB_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    return json.dumps(data, ensure_ascii=False)


def load_system_prompt(kb_context: str) -> str:
    """Загружает промпт из prompt.txt (или prompt.example.txt) и подставляет БЗ."""
    target_file = PROMPT_FILE if os.path.exists(PROMPT_FILE) else PROMPT_EXAMPLE_FILE
    if not os.path.exists(target_file):
        raise FileNotFoundError("Не найден ни prompt.txt, ни prompt.example.txt")

    with open(target_file, "r", encoding="utf-8") as f:
        template = f.read()

    return template.replace("{kb_context}", kb_context)


KB_CONTEXT = load_kb()
SYSTEM_PROMPT = load_system_prompt(KB_CONTEXT)


def make_case_id(user_id: int | str) -> str:
    """Создаёт обезличенный идентификатор пользователя для журнала."""
    digest = hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()
    return f"user_{digest[:8]}"


async def ask_agent(user_message: str, user_id: int | str = "anon") -> str:
    """Обрабатывает сообщение пользователя, пишет лог и возвращает текст ответа."""
    case_id = make_case_id(user_id)

    try:
        response = await client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
            temperature=0.1,
        )

        raw_content = response.choices[0].message.content.strip()

        if raw_content.startswith("```"):
            raw_content = raw_content.strip("`")
            if raw_content.startswith("json"):
                raw_content = raw_content[4:].strip()

        parsed = json.loads(raw_content)
        category = parsed.get("category", "вопрос по бз")
        action = parsed.get("action", "escalated")
        activity = parsed.get("activity", "обращение пользователя")
        reply = parsed.get("reply", "Передаю ваш вопрос дежурному библиотекарю.")

        log_event(category=category, activity=activity, action=action, case_id=case_id)
        return reply

    except Exception as e:
        fallback_reply = (
            "Сейчас автоматический помощник временно недоступен. "
            "Пожалуйста, обратитесь напрямую на кафедру выдачи библиотеки или напишите на почту библиотеки."
        )
        log_event(
            category="системный сбой",
            activity=f"fallback ({type(e).__name__})",
            action="fallback",
            case_id=case_id,
        )
        return fallback_reply


