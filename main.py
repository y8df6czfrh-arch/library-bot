import asyncio
from fastapi import FastAPI, Request
import sqlite3
import os
import aiohttp
from aiogram import Bot, Dispatcher, F, types
import json

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory="."), name="static")

@app.get('/')
async def home():
    return {"status": "alive"}

async def keep_alive_ping():
    await asyncio.sleep(30)
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.get("https://СОЗДАЙ АКК И ВСТАВЬ СЮДА ЧАСТЬ ССЫЛКИ.onrender.com") as response:
                    print(f"[ПИНГ] Статус: {response.status}")
            except Exception as e:
                print(f"[ПИНГ] Ошибка: {e}")
            await asyncio.sleep(120)

TOKEN = "9199475753:AAEnyWK24Ux2uZKVAiNuWX5xI-yXwJlHRuc"
TOKEN = os.getenv("TG_BOT_TOKEN")
bot = Bot(token=TOKEN)
dp = Dispatcher()

async def auto_backup_task():
    await asyncio.sleep(90)
    while True:
        try:
            await backup_db_async()
        except Exception as e:
            print(f"[AUTO_BACKUP] {e}")
        await asyncio.sleep(300)

async def start_polling_safe():
    while True:
        try:
            await dp.start_polling(bot, skip_updates=True)
        except Exception as e:
            print(f"[POLLING CRASH] {e}")
            await asyncio.sleep(5)

async def main():
    print("=" * 50)
    print("[START] Запуск бота...")
    print("=" * 50)
    asyncio.create_task(keep_alive_ping())
    asyncio.create_task(start_polling_safe())
    asyncio.create_task(auto_backup_task())
    port = int(os.environ.get("PORT", 10000))
    config = uvicorn.Config(app, host="0.0.0.0", port=port, loop="asyncio")
    server = uvicorn.Server(config)
    await server.serve()

if __name__ == '__main__':
    asyncio.run(main())
