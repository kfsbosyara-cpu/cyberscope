import asyncio
import logging
import os
import re
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application, CommandHandler, MessageHandler, ContextTypes, filters
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
BRAVE_API_KEY = os.getenv("BRAVE_API_KEY", "").strip()
DB_PATH = os.getenv("DB_PATH", "/data/cyberscope.db")
PORT = int(os.getenv("PORT", "8080"))
MAX_PER_MINUTE = int(os.getenv("MAX_PER_MINUTE", "5"))

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("cyberscope")

MENU = ReplyKeyboardMarkup(
    [
        [KeyboardButton("🔎 Начать поиск")],
        [KeyboardButton("ℹ️ Помощь"), KeyboardButton("🛡 Правила")],
    ],
    resize_keyboard=True,
)

# Search is intentionally limited to a public username or a public profile URL.
USERNAME_RE = re.compile(r"^@?[A-Za-z0-9_\.]{3,32}$")
ALLOWED_HOSTS = {
    "t.me", "telegram.me", "instagram.com", "www.instagram.com",
    "tiktok.com", "www.tiktok.com", "youtube.com", "www.youtube.com",
    "x.com", "twitter.com", "www.x.com", "github.com", "www.github.com",
    "vk.com", "www.vk.com"
}

def init_db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    with sqlite3.connect(DB_PATH) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS searches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                query TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_search_user ON searches(user_id)")

def valid_target(value: str) -> bool:
    value = value.strip()
    if USERNAME_RE.fullmatch(value):
        return True
    if value.startswith(("https://", "http://")):
        try:
            parsed = urlparse(value)
            host = (parsed.hostname or "").lower()
            return parsed.scheme == "https" and host in ALLOWED_HOSTS and bool(parsed.path.strip("/"))
        except ValueError:
            return False
    return False

def normalize_target(value: str) -> str:
    value = value.strip()
    if value.startswith("http"):
        return value
    return value.lstrip("@")

def save_search(user_id: int, query: str):
    with sqlite3.connect(DB_PATH) as con:
        con.execute(
            "INSERT INTO searches(user_id, query, created_at) VALUES (?, ?, ?)",
            (user_id, query, datetime.now(timezone.utc).isoformat())
        )

def rate_allowed(context: ContextTypes.DEFAULT_TYPE) -> bool:
    now = time.time()
    history = [t for t in context.user_data.get("requests", []) if now - t < 60]
    if len(history) >= MAX_PER_MINUTE:
        context.user_data["requests"] = history
        return False
    history.append(now)
    context.user_data["requests"] = history
    return True

async def search_public_web(query: str) -> list[dict]:
    if not BRAVE_API_KEY:
        return []
    headers = {"Accept": "application/json", "X-Subscription-Token": BRAVE_API_KEY}
    params = {"q": query, "count": 6, "safesearch": "strict"}
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            "https://api.search.brave.com/res/v1/web/search",
            headers=headers, params=params
        )
        response.raise_for_status()
        payload = response.json()
    results = payload.get("web", {}).get("results", [])
    clean = []
    for item in results[:6]:
        url = item.get("url", "")
        if not url.startswith("https://"):
            continue
        clean.append({
            "title": item.get("title", "Без названия")[:180],
            "url": url[:500],
            "description": item.get("description", "")[:350],
        })
    return clean

def escape_html(value: str) -> str:
    return (value.replace("&", "&amp;").replace("<", "&lt;")
                 .replace(">", "&gt;").replace('"', "&quot;"))

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🔎 <b>CyberScope</b>\n\n"
        "Поиск публичных упоминаний и открытых профилей по нику или ссылке.\n\n"
        "Нажми «Начать поиск» и отправь публичный username или ссылку на профиль.",
        parse_mode="HTML", reply_markup=MENU
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Отправь username (например, @example_user) или ссылку на публичный профиль.\n"
        "Бот ищет только публичные страницы и показывает ссылки на источники.\n\n"
        "Номер телефона, карточку контакта, ФИО для поиска частного лица и закрытые данные "
        "бот не обрабатывает.",
        reply_markup=MENU
    )

async def rules(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🛡 Правила CyberScope\n\n"
        "• Только публичные страницы и открытые источники.\n"
        "• Не используйте сервис для преследования, угроз или раскрытия личных данных.\n"
        "• Мы не ищем домашние адреса, квартиры, закрытые чаты, пароли или частные контакты.\n"
        "• Результаты поиска могут быть неполными и требуют самостоятельной проверки.",
        reply_markup=MENU
    )

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    if text == "🔎 Начать поиск":
        await update.message.reply_text(
            "Пришли публичный username или ссылку на профиль.\n"
            "Например: @example_user"
        )
        return
    if text == "ℹ️ Помощь":
        await help_cmd(update, context)
        return
    if text == "🛡 Правила":
        await rules(update, context)
        return
    if update.message.contact:
        await update.message.reply_text(
            "Карточки контактов и номера телефонов не принимаются. "
            "Отправь публичный username или ссылку на профиль."
        )
        return
    if not valid_target(text):
        await update.message.reply_text(
            "Не удалось распознать запрос. Отправь публичный username "
            "(от 3 до 32 символов) или HTTPS-ссылку на профиль поддерживаемой платформы."
        )
        return
    if not rate_allowed(context):
        await update.message.reply_text("Слишком много запросов. Подожди минуту и попробуй снова.")
        return

    target = normalize_target(text)
    save_search(update.effective_user.id, target)
    status = await update.message.reply_text("🔍 Ищу публичные упоминания…")
    if not BRAVE_API_KEY:
        await status.edit_text(
            "⚙️ Поиск пока не настроен.\n\n"
            "Добавь BRAVE_API_KEY в переменные Railway, чтобы включить поиск по вебу."
        )
        return

    try:
        # Search for the exact public handle, not phone numbers or private identity attributes.
        query = f'"{target}"'
        results = await search_public_web(query)
        if not results:
            await status.edit_text("Публичных результатов не найдено.")
            return
        lines = ["🔎 <b>Результаты CyberScope</b>", "", "Найденные публичные страницы:"]
        for i, item in enumerate(results, 1):
            lines.append(
                f"\n<b>{i}. {escape_html(item['title'])}</b>\n"
                f"{escape_html(item['description'])}\n"
                f"{escape_html(item['url'])}"
            )
        lines.append("\n\n<i>Это совпадения из открытого веб-поиска, а не подтверждение личности.</i>")
        output = "\n".join(lines)
        # Telegram message limit is 4096 characters.
        await status.edit_text(output[:3900], parse_mode="HTML", disable_web_page_preview=True)
    except httpx.HTTPStatusError as exc:
        log.warning("Search provider returned HTTP %s", exc.response.status_code)
        await status.edit_text("Сервис поиска временно недоступен. Попробуй позже.")
    except Exception:
        log.exception("Search failed")
        await status.edit_text("Во время поиска произошла ошибка. Попробуй позже.")

async def on_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Карточки контактов не принимаются. Для проверки отправь публичный username "
        "или ссылку на профиль."
    )

async def post_init(application: Application):
    init_db()
    log.info("Telegram bot initialized")

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if not BOT_TOKEN:
        log.error("BOT_TOKEN is missing")
        yield
        return
    application = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_cmd))
    application.add_handler(MessageHandler(filters.CONTACT, on_contact))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    await application.initialize()
    await application.start()
    await application.updater.start_polling(drop_pending_updates=True)
    app.state.telegram_app = application
    log.info("CyberScope polling started")
    try:
        yield
    finally:
        await application.updater.stop()
        await application.stop()
        await application.shutdown()

app = FastAPI(title="CyberScope", lifespan=lifespan)

@app.get("/")
async def root():
    return {"service": "CyberScope", "status": "ok"}

@app.get("/health")
async def health():
    return {"status": "healthy", "bot_configured": bool(BOT_TOKEN),
            "search_configured": bool(BRAVE_API_KEY)}
