import asyncio
import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import List, Dict

from dotenv import load_dotenv
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import yt_dlp


logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

USER_RESULTS_KEY = "search_results"
AWAITING_QUERY_KEY = "awaiting_query"


def make_main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton("🔎 Поиск трека")],
            [KeyboardButton("🪟 Открыть плеер")],
            [KeyboardButton("🔥 Популярное"), KeyboardButton("❓ Помощь")],
        ],
        resize_keyboard=True,
    )


def make_open_player_inline() -> InlineKeyboardMarkup | None:
    if not WEBAPP_URL:
        return None
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Открыть плеер", web_app=WebAppInfo(url=WEBAPP_URL))]]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "Привет! Я музыкальный бот.\n\n"
        "Что умею:\n"
        "- искать треки по названию\n"
        "- отправлять музыку в Telegram как аудио\n"
        "- открыть отдельное окно плеера\n"
        "- быстрое управление через кнопки\n\n"
        "Нажми «🔎 Поиск трека» и отправь запрос."
    )
    await update.message.reply_text(text, reply_markup=make_main_keyboard())
    open_markup = make_open_player_inline()
    if open_markup:
        await update.message.reply_text(
            "Или открой отдельное окно:",
            reply_markup=open_markup,
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "Команды:\n"
        "/start - старт\n"
        "/help - помощь\n\n"
        "/open - открыть Web App\n\n"
        "Интерфейс:\n"
        "- 🔎 Поиск трека: введи название/исполнителя\n"
        "- 🪟 Открыть плеер: отдельное окно Telegram Web App\n"
        "- 🔥 Популярное: быстрые примеры запросов"
    )
    await update.message.reply_text(text, reply_markup=make_main_keyboard())


async def open_webapp(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    open_markup = make_open_player_inline()
    if not open_markup:
        await update.message.reply_text(
            "WEBAPP_URL не настроен.\n"
            "Добавь WEBAPP_URL в .env (https://...) и перезапусти бота.",
            reply_markup=make_main_keyboard(),
        )
        return
    await update.message.reply_text(
        "Нажми кнопку, чтобы открыть интерфейс:",
        reply_markup=open_markup,
    )


async def handle_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return

    msg = update.message.text.strip()

    if msg == "🔎 Поиск трека":
        context.user_data[AWAITING_QUERY_KEY] = True
        await update.message.reply_text(
            "Отправь название трека или исполнителя.\n"
            "Пример: The Weeknd Blinding Lights"
        )
        return

    if msg == "❓ Помощь":
        await help_command(update, context)
        return

    if msg == "🪟 Открыть плеер":
        open_markup = make_open_player_inline()
        if not open_markup:
            await update.message.reply_text(
                "WEBAPP_URL не настроен.\n"
                "Добавь WEBAPP_URL в .env (https://...)\n"
                "и перезапусти бота."
            )
            return
        await update.message.reply_text(
            "Нажми кнопку, чтобы открыть отдельное окно плеера:",
            reply_markup=open_markup,
        )
        return

    if msg == "🔥 Популярное":
        examples = [
            "Imagine Dragons Believer",
            "Eminem Lose Yourself",
            "Queen Bohemian Rhapsody",
            "Arctic Monkeys 505",
            "Linkin Park Numb",
        ]
        kb = [
            [InlineKeyboardButton(title, callback_data=f"quick:{idx}")]
            for idx, title in enumerate(examples)
        ]
        context.user_data["quick_examples"] = examples
        await update.message.reply_text(
            "Выбери запрос из популярных:",
            reply_markup=InlineKeyboardMarkup(kb),
        )
        return

    if context.user_data.get(AWAITING_QUERY_KEY):
        context.user_data[AWAITING_QUERY_KEY] = False
        chat = update.effective_chat
        if chat:
            await run_search(chat.id, context, msg)
        return

    await update.message.reply_text(
        "Используй кнопки меню ниже 👇", reply_markup=make_main_keyboard()
    )


async def handle_quick_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return

    await query.answer()
    data = query.data or ""
    if not data.startswith("quick:"):
        return

    try:
        idx = int(data.split(":")[1])
        examples: List[str] = context.user_data.get("quick_examples", [])
        selected = examples[idx]
    except (ValueError, IndexError, KeyError):
        await query.edit_message_text("Не удалось выбрать запрос.")
        return

    await query.edit_message_text(f"Ищу: {selected}")
    chat = update.effective_chat
    if chat:
        await run_search(chat.id, context, selected)


def _search_tracks(query: str, limit: int = 5) -> List[Dict]:
    ydl_opts = {
        "quiet": True,
        "skip_download": True,
        "extract_flat": True,
        "default_search": f"ytsearch{limit}",
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        result = ydl.extract_info(query, download=False)

    entries = result.get("entries", []) if isinstance(result, dict) else []
    tracks = []
    for item in entries:
        if not item:
            continue
        tracks.append(
            {
                "title": item.get("title", "Без названия"),
                "url": item.get("url") or item.get("webpage_url"),
                "duration": item.get("duration") or 0,
            }
        )
    return tracks


async def run_search(chat_id: int, context: ContextTypes.DEFAULT_TYPE, query: str) -> None:
    await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
    await context.bot.send_message(chat_id=chat_id, text=f"Ищу по запросу: {query}")

    try:
        results = await asyncio.to_thread(_search_tracks, query, 5)
    except Exception as exc:
        logger.exception("Search failed: %s", exc)
        await context.bot.send_message(
            chat_id=chat_id,
            text="Ошибка поиска. Попробуй другой запрос.",
            reply_markup=make_main_keyboard(),
        )
        return

    if not results:
        await context.bot.send_message(
            chat_id=chat_id,
            text="Ничего не найдено. Попробуй уточнить запрос.",
            reply_markup=make_main_keyboard(),
        )
        return

    context.user_data[USER_RESULTS_KEY] = results

    kb = []
    for i, track in enumerate(results):
        duration = int(track.get("duration", 0))
        m, s = divmod(duration, 60)
        label = f"{track['title']} ({m}:{s:02d})" if duration else track["title"]
        kb.append([InlineKeyboardButton(label[:64], callback_data=f"pick:{i}")])

    await context.bot.send_message(
        chat_id=chat_id,
        text="Выбери трек для отправки:",
        reply_markup=InlineKeyboardMarkup(kb),
    )


def _sanitize_filename(text: str) -> str:
    text = re.sub(r'[\\/:*?"<>|]+', "", text).strip()
    return text[:80] or f"track-{uuid.uuid4().hex[:8]}"


def _download_audio(track_url: str, title_hint: str) -> Path:
    safe_title = _sanitize_filename(title_hint)
    out_tmpl = str(DOWNLOAD_DIR / f"{safe_title}-%(id)s.%(ext)s")

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": out_tmpl,
        "noplaylist": True,
        "quiet": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(track_url, download=True)
        downloaded = Path(ydl.prepare_filename(info))
        mp3_file = downloaded.with_suffix(".mp3")
        return mp3_file


async def handle_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return

    await query.answer()
    data = query.data or ""
    if not data.startswith("pick:"):
        return

    try:
        idx = int(data.split(":")[1])
        results: List[Dict] = context.user_data.get(USER_RESULTS_KEY, [])
        track = results[idx]
    except (ValueError, IndexError, KeyError):
        await query.edit_message_text("Не удалось выбрать трек. Повтори поиск.")
        return

    title = track.get("title", "Без названия")
    url = track.get("url")
    if not url:
        await query.edit_message_text("Ссылка на трек не найдена.")
        return

    await query.edit_message_text(f"Загружаю: {title}\nЭто может занять 10-40 секунд...")
    chat = update.effective_chat
    if not chat:
        return

    await context.bot.send_chat_action(chat_id=chat.id, action=ChatAction.UPLOAD_AUDIO)

    try:
        audio_path = await asyncio.to_thread(_download_audio, url, title)
    except Exception as exc:
        logger.exception("Download failed: %s", exc)
        await context.bot.send_message(
            chat_id=chat.id,
            text=(
                "Не удалось скачать аудио.\n"
                "Проверь, что у тебя установлен ffmpeg, и попробуй еще раз."
            ),
            reply_markup=make_main_keyboard(),
        )
        return

    try:
        with audio_path.open("rb") as f:
            await context.bot.send_audio(
                chat_id=chat.id,
                audio=f,
                title=title[:64],
                performer="From Search",
                caption="Готово! Если нужно, ищи еще 🎵",
            )
    finally:
        if audio_path.exists():
            audio_path.unlink(missing_ok=True)

    await context.bot.send_message(
        chat_id=chat.id,
        text="Что дальше?",
        reply_markup=make_main_keyboard(),
    )


async def handle_webapp_data(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.web_app_data:
        return

    raw = update.message.web_app_data.data
    chat = update.effective_chat
    if not chat:
        return

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        await update.message.reply_text("Некорректные данные из Web App.")
        return

    action = payload.get("action")
    if action == "search":
        query = str(payload.get("query", "")).strip()
        if not query:
            await update.message.reply_text("Введи поисковый запрос в окне плеера.")
            return
        await run_search(chat.id, context, query)
        return

    await update.message.reply_text("Неизвестное действие из Web App.")


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN не найден. Добавь его в .env")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("open", open_webapp))
    app.add_handler(CallbackQueryHandler(handle_quick_pick, pattern=r"^quick:"))
    app.add_handler(CallbackQueryHandler(handle_pick, pattern=r"^pick:"))
    app.add_handler(
        MessageHandler(filters.StatusUpdate.WEB_APP_DATA, handle_webapp_data)
    )
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_menu))

    logger.info("Bot started")
    app.run_polling()


if __name__ == "__main__":
    main()
