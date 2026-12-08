import asyncio
import json
import logging
import uuid
import os
import time
import re
import difflib
from os import getenv
from dotenv import load_dotenv

import aiohttp 
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import (
    InlineQuery, InlineQueryResultArticle, InputTextMessageContent, 
    InlineKeyboardMarkup, InlineKeyboardButton
)
from openai import AsyncOpenAI
from aiohttp import web

load_dotenv()

# --- 1. ИНИЦИАЛИЗАЦИЯ ---
bot = Bot(token=getenv("TG_TOKEN"))
dp = Dispatcher(storage=MemoryStorage())

client = AsyncOpenAI(
    base_url="https://api.groq.com/openai/v1",
    api_key=getenv("GROQ_API_KEY"),
    timeout=30.0
)

MODEL_NAME = "openai/gpt-oss-20b" 
LIBRARIAN_PASS = getenv("LIBRARIAN_PASSWORD", "admin123")
GITHUB_TOKEN = getenv("GITHUB_TOKEN")
GIST_ID = getenv("GIST_ID")
GIST_FILENAME = "bot_data.json"
RENDER_URL = getenv("RENDER_EXTERNAL_URL")

db_cache = {}
db_is_loaded = False 
user_popular_cache = {} 
BOT_USERNAME = "" # Заполним при старте

# Регулярки
PROFANITY_REGEX = re.compile(r'(?i)\b(ху[йяе]|пизд|бля[дт]|залуп|мудак|мудил|пидор|шлюх|дроч|гандон|сучар|сукин|манда|вагин|жоп[аыу]|г[ао]вн|срак)\b')
SPAM_REGEX = re.compile(r'(?i)^(лол|кек|ахах|хех|ахаха|лмао|рофл|азаза|ааа|эээ|ну|да|нет|пук|олол|\W+)$')

def is_gibberish(text: str) -> bool:
    text = text.strip().lower()
    if len(text) < 3: return True
    if not re.search(r'[аеёиоуыэюяaeiouy]', text): return True
    if re.search(r'[бвгджзйклмнпрстфхцчшщbcdfghjklmnpqrstvwxz]{4,}', text): return True
    return False

# Загрузка базовой базы знаний
try:
    with open("kb.json", "r", encoding="utf-8") as f:
        BASE_KB = json.load(f)
except Exception as e:
    logging.error(f"Ошибка загрузки kb.json: {e}")
    BASE_KB = []

KB_LIST = []
KB_TEXT = ""

def rebuild_kb():
    global KB_LIST, KB_TEXT
    custom_kb = db_cache.get("custom_kb", [])
    full_kb = BASE_KB + custom_kb
    
    KB_LIST = [item['question'].strip().lower() for item in full_kb]
    KB_TEXT = "\n".join([f"В: {item['question']}\nО: {item['answer']}" for item in full_kb])

class BotStates(StatesGroup):
    choosing_role = State()
    waiting_password = State()
    user_chat = State()
    waiting_clarification = State()

# --- 2. РАБОТА С GIST ---
def get_default_cache():
    return {"users": {}, "histories": {}, "escalations": {}, "warnings": {}, "blocked": [], "popular_queries": {}, "custom_kb": [], "bad_ratings": {}}

async def load_data_from_gist():
    global db_cache, db_is_loaded
    if not GITHUB_TOKEN or not GIST_ID:
        db_cache = get_default_cache(); db_is_loaded = True; rebuild_kb(); return

    url = f"https://api.github.com/gists/{GIST_ID}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github.v3+json"}
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    content_str = data["files"].get(GIST_FILENAME, {}).get("content", "")
                    if content_str and content_str.strip() != "{}":
                        try: db_cache = json.loads(content_str)
                        except: db_cache = get_default_cache()
                    else: db_cache = get_default_cache()
                    db_is_loaded = True
                else: db_cache = get_default_cache(); db_is_loaded = False
    except Exception: db_cache = get_default_cache(); db_is_loaded = False
    
    for key, val in get_default_cache().items():
        if key not in db_cache: db_cache[key] = val
    rebuild_kb()

async def save_data_to_gist():
    if not db_is_loaded or not GITHUB_TOKEN or not GIST_ID: return
    url = f"https://api.github.com/gists/{GIST_ID}"
    headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github.v3+json"}
    content_str = json.dumps(db_cache, ensure_ascii=False, indent=2)
    payload = {"files": {GIST_FILENAME: {"content": content_str}}}
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            await session.patch(url, headers=headers, json=payload)
    except Exception: pass

async def auto_save_loop():
    while True:
        await asyncio.sleep(15)
        await save_data_to_gist()

async def keep_alive_loop():
    if not RENDER_URL: return
    while True:
        await asyncio.sleep(600)
        try:
            async with aiohttp.ClientSession() as session:
                await session.get(RENDER_URL)
        except Exception: pass

# --- 3. ОБЕРТКИ И УМНЫЙ КЭШ ---
async def get_user_role(user_id: int) -> str | None: return db_cache.get("users", {}).get(str(user_id))
async def set_user_role(user_id: int, role: str): db_cache.setdefault("users", {})[str(user_id)] = role

async def get_history(user_id: int) -> list: 
    hist = db_cache.get("histories", {}).get(str(user_id), [])[-4:]
    return [msg for msg in hist if isinstance(msg, dict) and "role" in msg and "content" in msg]

async def add_history(user_id: int, role: str, content: str):
    db_cache.setdefault("histories", {}).setdefault(str(user_id), []).append({"role": role, "content": content})
    if len(db_cache["histories"][str(user_id)]) > 10:
        db_cache["histories"][str(user_id)] = db_cache["histories"][str(user_id)][-10:]

async def clear_history(user_id: int):
    if "histories" in db_cache and str(user_id) in db_cache["histories"]: db_cache["histories"][str(user_id)] = []

async def get_active_librarians() -> list: return [int(uid) for uid, role in db_cache.get("users", {}).items() if role == 'librarian']
async def is_user_blocked(user_id: int) -> bool: return user_id in db_cache.get("blocked", [])

async def add_warning(user_id: int) -> int:
    warnings = db_cache.setdefault("warnings", {})
    warnings[str(user_id)] = warnings.get(str(user_id), 0) + 1
    return warnings[str(user_id)]

async def block_user(user_id: int):
    if user_id not in db_cache.setdefault("blocked", []): db_cache["blocked"].append(user_id)

def check_smart_cache(user_text: str, cutoff=0.6):
    if not KB_LIST: return None
    clean_text = re.sub(r'[^\w\s]', '', user_text.strip().lower())
    clean_kb = [re.sub(r'[^\w\s]', '', q) for q in KB_LIST]
    
    matches = difflib.get_close_matches(clean_text, clean_kb, n=1, cutoff=cutoff)
    if matches:
        matched_q = matches[0]
        custom_kb = db_cache.get("custom_kb", [])
        full_kb = BASE_KB + custom_kb
        for item in full_kb:
            if re.sub(r'[^\w\s]', '', item['question'].strip().lower()) == matched_q:
                return item['answer']
    return None

# --- 4. СКРЫТАЯ БИБЛИОТЕКА (ТОП) ---
def update_popular_queries(new_topic: str):
    if not new_topic or len(new_topic) < 3: return
    new_topic = new_topic.strip() 
    
    blacklist = ["ответ:", "тема:", "library_question", "need_human", "need_clarification", "chit_chat", "off_topic", "стиль общения", "смайлики"]
    if any(bad_word in new_topic.lower() for bad_word in blacklist): return

    pq = db_cache.setdefault("popular_queries", {})
    if not pq: pq[new_topic] = 1; return

    exact_match = None
    for existing in pq.keys():
        if existing.lower().strip() == new_topic.lower().strip():
            exact_match = existing
            break

    if not exact_match:
        matches = difflib.get_close_matches(new_topic, list(pq.keys()), n=1, cutoff=0.85)
        if matches: exact_match = matches[0]

    if exact_match: pq[exact_match] += 1
    else: pq[new_topic] = 1

# --- 5. ВСПОМОГАТЕЛЬНЫЕ ---
async def send_followup(chat_id: int):
    try:
        builder = InlineKeyboardBuilder()
        builder.button(text="🔥 Популярные вопросы", callback_data="show_popular")
        await bot.send_message(chat_id, "Задайте ваш вопрос!", reply_markup=builder.as_markup())
    except Exception: pass

async def run_live_timer(status_message: types.Message):
    seconds = 0
    try:
        while True:
            await asyncio.sleep(2)
            seconds += 2
            try: await status_message.edit_text(f"⏳ Обрабатываю... ({seconds} сек.)")
            except Exception: pass
    except asyncio.CancelledError: pass

def get_feedback_keyboard(case_id: str):
    builder = InlineKeyboardBuilder()
    builder.button(text="👍", callback_data=f"fb_good_{case_id}")
    builder.button(text="👎", callback_data=f"fb_bad_{case_id}")
    builder.button(text="👨‍💻 Позвать библиотекаря", callback_data="call_lib")
    builder.adjust(2, 1)
    return builder.as_markup()

async def send_to_librarian(user_id: int, original_text: str, final_text: str, case_id: str):
    librarians = await get_active_librarians()
    if not librarians:
        await bot.send_message(user_id, "(Сейчас нет библиотекарей онлайн).")
        return False
    
    history = await get_history(user_id)
    context_text = "\n".join([f"{'Студент' if m['role']=='user' else 'Бот'}: {m['content']}" for m in history[-3:]])
    
    for lib_id in librarians:
        msg_text = f"❓ Вопрос (Кейс {case_id})\n\n"
        if original_text != final_text: msg_text += f"Изначальный запрос: {original_text}\n\n"
        msg_text += f"Детали: {final_text}\n\n"
        msg_text += f"--- Контекст ---\n{context_text}\n\nReply для ответа."
        
        try:
            sent_msg = await bot.send_message(chat_id=lib_id, text=msg_text)
            db_cache.setdefault("escalations", {})[f"{lib_id}:{sent_msg.message_id}"] = user_id
            await save_data_to_gist() 
        except Exception: return False
    return True

# --- 6. ПАРСЕР ---
def parse_llm_response(text: str):
    text = text.replace("<|constrain|>", "").replace("<|im_end|>", "").strip()
    result = {"category": "off_topic", "topic": "", "answer": "", "need_clarification": False, "clarification_question": ""}
    if not text: return result
    
    try:
        cat_m = re.search(r'КАТЕГОРИЯ:\s*([^\n]+)', text, re.IGNORECASE)
        if cat_m:
            c = cat_m.group(1).strip().lower()
            if "library" in c or "библиотек" in c: result["category"] = "library_question"
            elif "chit" in c or "общен" in c: result["category"] = "chit_chat"
            elif "human" in c or "человек" in c or "заявк" in c: result["category"] = "need_human"
            elif "clar" in c or "уточн" in c: result["category"] = "need_clarification"
            else: result["category"] = "off_topic"
            
        top_m = re.search(r'ТЕМА:\s*([^\n]+)', text, re.IGNORECASE)
        if top_m and top_m.group(1).strip().lower() not in ["", "нет", "пусто", "-"]: 
            result["topic"] = top_m.group(1).strip()
            
        ans_m = re.search(r'ОТВЕТ:\s*(.*)', text, re.IGNORECASE | re.DOTALL)
        if ans_m: 
            ans_text = ans_m.group(1).strip()
            ans_text = re.split(r'УТОЧНЕНИЕ:', ans_text, flags=re.IGNORECASE)[0].strip()
            ans_text = re.sub(r'(?i)ОТВЕТ:\s*', '', ans_text).strip(" .")
            result["answer"] = ans_text
        else:
            clean = re.sub(r'КАТЕГОРИЯ:\s*.*?\n', '', text, flags=re.IGNORECASE)
            clean = re.sub(r'ТЕМА:\s*.*?\n', '', clean, flags=re.IGNORECASE)
            clean = re.sub(r'УТОЧНЕНИЕ:\s*.*?\n', '', clean, flags=re.IGNORECASE)
            clean = re.sub(r'(?i)ОТВЕТ:\s*', '', clean)
            result["answer"] = clean.strip(" .")
            
        clar_m = re.search(r'УТОЧНЕНИЕ:\s*([^\n]+)', text, re.IGNORECASE)
        if clar_m and clar_m.group(1).strip().lower() not in ["", "нет", "пусто", "-"]:
            result["need_clarification"] = True
            result["clarification_question"] = clar_m.group(1).strip()
            
    except Exception as e: 
        result["answer"] = text.strip(" .")
    return result

# --- 7. ОСНОВНАЯ ЛОГИКА ---
async def process_user_query(message: types.Message, user_text: str, state: FSMContext):
    user_id = message.from_user.id
    case_id = str(uuid.uuid4())[:8]
    
    if SPAM_REGEX.match(user_text.strip()) or is_gibberish(user_text):
        await message.answer("Я не совсем понял. Задайте вопрос по работе библиотеки.")
        await send_followup(message.chat.id)
        return

    cached_answer = check_smart_cache(user_text)
    if cached_answer:
        await message.answer(cached_answer, reply_markup=get_feedback_keyboard(case_id))
        await send_followup(message.chat.id)
        return

    status_msg = await message.answer("⏳ Нейросеть обрабатывает запрос... (0 сек.)")
    timer_task = asyncio.create_task(run_live_timer(status_msg))

    await add_history(user_id, "user", user_text)
    history = await get_history(user_id)

    current_topics = list(db_cache.get("popular_queries", {}).keys())
    topics_instruction = ""
    if current_topics:
        topics_str = ", ".join([f'"{t}"' for t in current_topics[:15]])
        topics_instruction = f"СПИСОК СУЩЕСТВУЮЩИХ ТЕМ: [{topics_str}]. Если вопрос подходит, используй ИМЕННО ИХ."

    sys_prompt = f"""Ты — строгий ИИ-помощник библиотеки. 
    ТВОЯ БАЗА ЗНАНИЙ:
    {KB_TEXT}

    КРИТИЧЕСКИЕ ПРАВИЛА:
    1. Если ответа нет в базе, пиши: "В базе знаний нет этой информации, я передал вопрос библиотекарю." (категория need_human). ТЕМА ПУСТАЯ.
    2. CHIT_CHAT: "Привет" -> "Привет! Чем я могу помочь?", "Как дела" -> "У меня всё отлично!". ❌ ЗАПРЕЩЕНО задавать встречные вопросы.
    3. Политика, наука, личные темы — "off_topic". Ответ: "Я консультирую только по библиотеке."
    4. Бессмыслица — "chit_chat" и ответ: "Я вас не понял."
    5. Поиск книги БЕЗ автора/названия — "need_clarification" (ТЕМА: "Поиск книги", ОТВЕТ: "Уточните автора и название").
    6. Поиск книги С автором/названием, но в базе нет — "need_human".

    ПРАВИЛА ТЕМЫ (topic):
    - Заполняется для "library_question" и "need_clarification".
    - 2-5 слов на РУССКОМ (до 40 символов). Для книг используй кавычки: Поиск: "Война и мир" Л.Н.Толстой.
    - ⚠️ Если вопрос по смыслу совпадает с темой из СПИСКА, используй ИМЕННО ЕЁ.
    {topics_instruction}

    ФОРМАТ ОТВЕТА:
    КАТЕГОРИЯ: [категория]
    ТЕМА: [суть]
    ОТВЕТ: [ответ]
    УТОЧНЕНИЕ: [вопрос, если нужно]
    """

    raw_content = ""
    try:
        response = await client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "system", "content": sys_prompt}] + history,
            temperature=0.1
        )
        raw_content = response.choices[0].message.content.strip()
    except Exception as e:
        print(f"🚨 DEBUG: ОШИБКА API GROQ: {repr(e)}", flush=True)

    timer_task.cancel()
    try: await status_msg.delete()
    except Exception: pass

    if not raw_content:
        await message.answer("Извините, нейросеть временно недоступна.")
        await send_followup(message.chat.id)
        return

    result = parse_llm_response(raw_content)
    category, topic = result["category"], result["topic"]
    answer, need_clar = result["answer"], result["need_clarification"]
    clar_q = result["clarification_question"]

    await add_history(user_id, "assistant", answer)

    if category in ["library_question", "need_clarification"] and topic: 
        update_popular_queries(topic)

    if need_clar and category == "need_clarification":
        await message.answer(answer, reply_markup=get_feedback_keyboard(case_id))
        await state.update_data(original_request=user_text, case_id=case_id)
        await state.set_state(BotStates.waiting_clarification)
        return 

    if category == "need_human":
        if "передал" not in answer.lower() and "библиотекарю" not in answer.lower():
            answer += "\n\n👨‍💻 Я передал ваш вопрос библиотекарю."
        await message.answer(answer, reply_markup=get_feedback_keyboard(case_id))
        await send_to_librarian(user_id, user_text, user_text, case_id)
    else:
        await message.answer(answer, reply_markup=get_feedback_keyboard(case_id))

    await send_followup(message.chat.id)

# --- 8. ИНЛАЙН-РЕЖИМ ---
@dp.inline_query()
async def inline_handler(query: InlineQuery):
    text = query.query.strip()
    if not text: return
    
    cached_answer = check_smart_cache(text)
    results = []
    
    if cached_answer:
        results.append(
            InlineQueryResultArticle(
                id="1",
                title=f"✅ Ответ на: {text[:20]}...",
                description=cached_answer[:50] + "...",
                input_message_content=InputTextMessageContent(
                    message_text=f"❓ {text}\n\n💡 {cached_answer}"
                )
            )
        )
    else:
        # Если ответа нет, создаем кнопку для перехода в бота
        bot_link = f"https://t.me/{BOT_USERNAME}?start=inline"
        results.append(
            InlineQueryResultArticle(
                id="2",
                title="🤖 Задать вопрос боту",
                description="Нажмите, чтобы открыть чат с ботом",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="Открыть бота", url=bot_link)]
                ]),
                input_message_content=InputTextMessageContent(
                    message_text=f"Вопрос: {text}"
                )
            )
        )
    
    # Кнопка над списком результатов
    await query.answer(
        results, 
        cache_time=5, 
        switch_pm_text="🤖 Задать вопрос в боте", 
        switch_pm_parameter="inline"
    )

# --- 9. ХЭНДЛЕРЫ КНОПОК ---
@dp.callback_query(F.data.startswith("fb_good_"))
async def fb_good(callback: types.CallbackQuery):
    await callback.answer("Спасибо за оценку! 😊")
    await callback.message.edit_reply_markup(reply_markup=None)

@dp.callback_query(F.data.startswith("fb_bad_"))
async def fb_bad(callback: types.CallbackQuery):
    case_id = callback.data.split("_")[2]
    bad_ratings = db_cache.setdefault("bad_ratings", {})
    user_hist = db_cache.get("histories", {}).get(str(callback.from_user.id), [])
    last_user_msg = next((m["content"] for m in reversed(user_hist) if m["role"] == "user"), "Неизвестный вопрос")
    bad_ratings[case_id] = last_user_msg
    await save_data_to_gist()
    
    await callback.answer("Спасибо за обратную связь! Мы исправим этот ответ.")
    await callback.message.edit_reply_markup(reply_markup=None)

@dp.callback_query(F.data == "call_lib")
async def call_lib(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    user_id = callback.from_user.id
    
    user_hist = db_cache.get("histories", {}).get(str(user_id), [])
    last_q = next((m["content"] for m in reversed(user_hist) if m["role"] == "user"), "Без вопроса")
    
    case_id = str(uuid.uuid4())[:8]
    await callback.message.answer("✅ Я передал ваш последний вопрос библиотекарю. Ожидайте ответа.")
    await send_to_librarian(user_id, last_q, last_q, case_id)
    await callback.message.edit_reply_markup(reply_markup=None)

# --- 10. АДМИН-КОМАНДЫ ---
@dp.message(Command("report"))
async def cmd_report(message: types.Message):
    role = await get_user_role(message.from_user.id)
    if role != 'librarian': return
    
    users_count = len(db_cache.get("users", {}))
    esc_count = len(db_cache.get("escalations", {}))
    pq = db_cache.get("popular_queries", {})
    top_3 = sorted(pq.items(), key=lambda x: x[1], reverse=True)[:3]
    top_str = "\n".join([f"- {q[0]} ({q[1]})" for q in top_3])
    
    report = f"📊 **Сводка:**\n👥 Пользователей: {users_count}\n❓ Вопросов в топе: {len(pq)}\n🚨 Активных эскалаций: {esc_count}\n\n🔥 **Топ-3:**\n{top_str}"
    await message.answer(report)

@dp.message(Command("send"))
async def cmd_send(message: types.Message):
    role = await get_user_role(message.from_user.id)
    if role != 'librarian': return
    
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("⚠️ Формат: `/send 123456789 Текст сообщения`")
        return
    
    try:
        await bot.send_message(int(parts[1]), f"✉️ **Сообщение от библиотекаря:**\n\n{parts[2]}")
        await message.answer("✅ Отправлено!")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

@dp.message(Command("add_kb"))
async def cmd_add_kb(message: types.Message):
    role = await get_user_role(message.from_user.id)
    if role != 'librarian': return
    
    parts = message.text.split("|")
    if len(parts) != 2:
        await message.answer("⚠️ Формат: `/add_kb Вопрос | Ответ`")
        return
    
    q = parts[0].replace("/add_kb", "").strip()
    a = parts[1].strip()
    
    custom_kb = db_cache.setdefault("custom_kb", [])
    custom_kb.append({"question": q, "answer": a})
    
    rebuild_kb()
    await save_data_to_gist()
    await message.answer(f"✅ Добавлено в базу знаний!\n\nВ: {q}\nО: {a}")

@dp.message(Command("bad_answers"))
async def cmd_bad_answers(message: types.Message):
    role = await get_user_role(message.from_user.id)
    if role != 'librarian': return
    
    bad = db_cache.get("bad_ratings", {})
    if not bad:
        await message.answer("🎉 Пока нет плохих оценок!")
        return
        
    text = "👎 **Вопросы с плохими ответами (требуют внимания):**\n\n"
    for case_id, question in list(bad.items())[-10:]:
        text += f"- {question}\n"
    await message.answer(text)

# --- 11. ОСТАЛЬНЫЕ ХЭНДЛЕРЫ ---
@dp.message(Command("reset"))
async def cmd_reset(message: types.Message, state: FSMContext):
    await clear_history(message.from_user.id); await state.clear()
    await message.answer("🧹 История диалога очищена."); await send_followup(message.chat.id)

@dp.message(Command("cancel"))
async def cmd_cancel(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state == BotStates.waiting_clarification.state:
        await state.set_state(BotStates.user_chat)
        await message.answer("❌ Уточнение отменено.")
        await send_followup(message.chat.id)
    else:
        await message.answer("Вам нечего отменять.")

@dp.message(Command("clearall"))
async def cmd_clearall(message: types.Message, state: FSMContext):
    global db_cache
    db_cache = get_default_cache(); await save_data_to_gist(); await state.clear()
    rebuild_kb()
    await message.answer("🔥 **ПОЛНАЯ ОЧИСТКА!** \nВсе данные удалены. Напиши /start.")

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    if await is_user_blocked(user_id): await message.answer("⛔ Вы были заблокированы."); return
    role = await get_user_role(user_id)
    if role == 'librarian': await message.answer("Вы авторизованы как Библиотекарь.\nДоступные команды: /report, /send, /add_kb, /bad_answers, /logout"); await state.clear(); return
    elif role == 'user':
        await message.answer("Вы вошли как Пользователь. Задайте вопрос! (Сбросить: /reset)")
        await state.set_state(BotStates.user_chat); await send_followup(message.chat.id); return

    await state.clear()
    builder = InlineKeyboardBuilder()
    builder.button(text="👨‍🎓 Я студент", callback_data="role_user")
    builder.button(text="📚 Я библиотекарь", callback_data="role_librarian")
    await message.answer("Привет! Выберите вашу роль:", reply_markup=builder.as_markup())
    await state.set_state(BotStates.choosing_role)

@dp.message(Command("logout"))
async def cmd_logout(message: types.Message, state: FSMContext):
    await set_user_role(message.from_user.id, None); await state.clear()
    await message.answer("🚪 Вы вышли из аккаунта. Нажмите /start.")

@dp.callback_query(BotStates.choosing_role, F.data == "role_user")
async def process_user_role(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer(); await set_user_role(callback.from_user.id, 'user'); await clear_history(callback.from_user.id)
    try: await callback.message.edit_text("Вы вошли как Пользователь!")
    except Exception: await callback.message.answer("Вы вошли как Пользователь!")
    await state.set_state(BotStates.user_chat); await send_followup(callback.message.chat.id)

@dp.callback_query(BotStates.choosing_role, F.data == "role_librarian")
async def process_librarian_role(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    try: await callback.message.edit_text("Введите пароль библиотекаря:")
    except Exception: await callback.message.answer("Введите пароль библиотекаря:")
    await state.set_state(BotStates.waiting_password)

@dp.message(BotStates.waiting_password)
async def check_password(message: types.Message, state: FSMContext):
    if message.text == LIBRARIAN_PASS:
        await set_user_role(message.from_user.id, 'librarian')
        await message.answer("✅ Авторизация успешна. Ждите вопросы.\nКоманды: /report, /send, /add_kb, /bad_answers"); await state.clear()
    else: await message.answer("❌ Неверный пароль.")

@dp.callback_query(F.data == "show_popular")
async def show_popular_queries(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    pq = db_cache.get("popular_queries", {})
    if not pq: await callback.message.answer("Пока нет популярных запросов."); return

    top_queries = sorted(pq.items(), key=lambda x: x[1], reverse=True)[:5]
    user_popular_cache[callback.from_user.id] = [q[0] for q in top_queries]

    builder = InlineKeyboardBuilder()
    for i, (query, count) in enumerate(top_queries):
        btn_text = query[:35] + "..." if len(query) > 38 else query
        builder.button(text=f"{btn_text} ({count})", callback_data=f"pop_{i}")
    builder.adjust(1)
    await callback.message.answer("🔥 **Самые частые вопросы:**", reply_markup=builder.as_markup())

@dp.callback_query(F.data.startswith("pop_"))
async def process_popular_click(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer(); user_id = callback.from_user.id; idx = int(callback.data.split("_")[1])
    query_list = user_popular_cache.get(user_id, [])
    if idx < len(query_list):
        await message_reply_pop(callback.message, query_list[idx], state)
    else: await callback.message.answer("❌ Список устарел. Нажмите кнопку еще раз.")

async def message_reply_pop(message: types.Message, text: str, state: FSMContext):
    await message.answer(f"Ваш запрос: {text}")
    await process_user_query(message, text, state)

# --- 12. ГЛАВНЫЙ ОБРАБОТЧИК ТЕКСТА ---
@dp.message(F.text)
async def global_text_handler(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    role = await get_user_role(user_id)
    
    if role == 'librarian':
        if not message.reply_to_message: 
            await message.answer("⚠️ Чтобы ответить студенту, зажмите его сообщение и выберите 'Ответ' (Reply).")
            return
        key = f"{user_id}:{message.reply_to_message.message_id}"
        target_id = db_cache.get("escalations", {}).get(key)
        if target_id:
            try:
                await bot.send_message(target_id, f"👨‍💻 **Ответ библиотекаря:**\n\n{message.text}")
                await send_followup(target_id)
                await message.answer("✅ Отправлено студенту!")
                if key in db_cache["escalations"]: 
                    del db_cache["escalations"][key]
                    await save_data_to_gist()
            except Exception as e: await message.answer(f"❌ Ошибка отправки: {e}")
        else: await message.answer("❌ Связь потеряна.")
        return
        
    if await is_user_blocked(user_id): await message.answer("⛔ Вы были заблокированы за нарушение правил."); return

    if PROFANITY_REGEX.search(message.text):
        warnings = await add_warning(user_id)
        if warnings >= 3: await block_user(user_id); await message.answer("🚫 **Вы заблокированы навсегда.**")
        else: await message.answer(f"⚠️ **Предупреждение {warnings}/3.** Нецензурная лексика запрещена."); await send_followup(message.chat.id)
        return 

    current_state = await state.get_state()
    if current_state == BotStates.waiting_clarification.state:
        if is_gibberish(message.text):
            await state.set_state(BotStates.user_chat)
            await message.answer("Похоже, вы ввели бессмыслицу. Возвращаемся в обычный режим.")
            await send_followup(message.chat.id)
            return

        data = await state.get_data()
        original_request = data.get("original_request", "")
        clean_book_name = message.text.strip()[:40]
        update_popular_queries(f"Поиск: {clean_book_name}")

        await message.answer("✅ Спасибо! Передаю ваш запрос библиотекарю.")
        await send_to_librarian(user_id, original_request, message.text, data.get("case_id", ""))
        await state.set_state(BotStates.user_chat); await send_followup(message.chat.id)
        return

    await process_user_query(message, message.text, state)

# --- 13. УВЕДОМЛЕНИЕ И ЗАПУСК ---
async def notify_users_on_startup():
    await asyncio.sleep(5) 
    user_ids = [int(uid) for uid in db_cache.get("users", {}).keys()]
    if not user_ids: return
    text = "🚀 **Чат-бот обновлён!**\nТеперь я работаю ещё быстрее. Задайте вопрос или нажмите /start."
    for user_id in user_ids:
        try:
            await bot.send_message(chat_id=user_id, text=text, parse_mode="Markdown")
            await asyncio.sleep(0.05) 
        except Exception: pass

async def handle_ping(request): return web.Response(text="Bot is running!")
async def start_web_server():
    app = web.Application(); app.router.add_get('/', handle_ping)
    runner = web.AppRunner(app); await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, '0.0.0.0', port); await site.start()

async def main():
    global BOT_USERNAME
    logging.basicConfig(level=logging.INFO)
    print("=== БОТ ЗАПУЩЕН ===", flush=True)
    
    # Получаем имя пользователя бота для инлайн-режима
    bot_info = await bot.get_me()
    BOT_USERNAME = bot_info.username
    print(f"--> Username бота: @{BOT_USERNAME}", flush=True)
    
    await load_data_from_gist()
    asyncio.create_task(auto_save_loop()); asyncio.create_task(keep_alive_loop())
    asyncio.create_task(notify_users_on_startup())
    await start_web_server(); await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
