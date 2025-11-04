"""
Многофункциональный Telegram-бот на telebot (PyTelegramBotAPI)
Без ООП (функциональный стиль).
"""

import os
import json
import time
import sqlite3
import logging
from datetime import datetime, timezone
from functools import wraps
from dotenv import load_dotenv

import telebot
from telebot import types

# ---------------------------
#  Конфигурация / Логирование
# ---------------------------
load_dotenv()

TOKEN = os.getenv("TOKEN") or "8215850707:AAE4VbCe_1bg_nYl96wrtvDoqpnZivXkf9A"
DB_PATH = os.getenv("DB_PATH") or "bot_data.sqlite"
FILES_DIR = os.getenv("FILES_DIR") or "files"
ADMIN_IDS = [int(x.strip()) for x in (os.getenv("ADMIN_IDS") or "").split(",") if x.strip().isdigit()]

if not os.path.exists(FILES_DIR):
    os.makedirs(FILES_DIR)

# logging
logger = logging.getLogger("multibot")
logger.setLevel(logging.INFO)
fh = logging.FileHandler("bot.log", encoding="utf-8")
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
fh.setFormatter(formatter)
logger.addHandler(fh)

# telebot
bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

# ---------------------------
#  Простые утилиты
# ---------------------------
def now_iso():
    return datetime.now(timezone.utc).isoformat()

def to_json(d):
    return json.dumps(d, ensure_ascii=False)

def from_json(s, default=None):
    try:
        return json.loads(s) if s else default
    except Exception:
        return default

# ---------------------------
#  DB: простые функции
# ---------------------------
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    # users
    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        first_name TEXT,
        last_name TEXT,
        username TEXT,
        lang TEXT DEFAULT 'ru',
        is_admin INTEGER DEFAULT 0,
        created_at TEXT,
        settings TEXT
    );
    """)
    # files
    cur.execute("""
    CREATE TABLE IF NOT EXISTS files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_id TEXT,
        user_id INTEGER,
        file_name TEXT,
        type TEXT,
        uploaded_at TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    """)
    # broadcasts
    cur.execute("""
    CREATE TABLE IF NOT EXISTS broadcasts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin_id INTEGER,
        text TEXT,
        sent_at TEXT
    );
    """)
    conn.commit()
    conn.close()

init_db()

# ---------------------------
#  Пользовательские функции
# ---------------------------
def register_user_if_needed(message):
    uid = message.from_user.id
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id FROM users WHERE id = ?", (uid,))
    if not cur.fetchone():
        cur.execute(
            "INSERT INTO users (id, first_name, last_name, username, lang, is_admin, created_at, settings) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (uid, message.from_user.first_name, message.from_user.last_name, message.from_user.username,
             'ru', 1 if uid in ADMIN_IDS else 0, now_iso(), to_json({"theme": "light"}))
        )
        conn.commit()
        logger.info(f"New user registered: {uid} ({message.from_user.username})")
    conn.close()

def get_user(uid):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, first_name, last_name, username, lang, is_admin, settings FROM users WHERE id = ?", (uid,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "id": row[0],
        "first_name": row[1],
        "last_name": row[2],
        "username": row[3],
        "lang": row[4],
        "is_admin": bool(row[5]),
        "settings": from_json(row[6], {})
    }

def set_user_setting(uid, key, value):
    user = get_user(uid)
    if not user:
        return False
    settings = user.get("settings") or {}
    settings[key] = value
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE users SET settings = ? WHERE id = ?", (to_json(settings), uid))
    conn.commit()
    conn.close()
    return True

# ---------------------------
#  Декораторы (admin, rate limit)
# ---------------------------
def admin_only(func):
    @wraps(func)
    def wrapper(message):
        uid = message.from_user.id
        user = get_user(uid)
        if not user or not user.get("is_admin"):
            bot.reply_to(message, "Эта команда доступна только администраторам.")
            return
        return func(message)
    return wrapper

# простой rate limit: dict user -> last_timestamp
_last_called = {}
RATE_LIMIT_SECONDS = 1.0

def rate_limited(func):
    @wraps(func)
    def wrapper(message, *args, **kwargs):
        uid = message.from_user.id
        t = time.time()
        last = _last_called.get(uid, 0)
        if t - last < RATE_LIMIT_SECONDS:
            # тихо игнорируем
            logger.debug(f"Rate limit: user {uid}")
            return
        _last_called[uid] = t
        return func(message, *args, **kwargs)
    return wrapper

# ---------------------------
#  Команды: /start, /help, /menu ...
# ---------------------------
@bot.message_handler(commands=['start'])
@rate_limited
def cmd_start(message):
    try:
        register_user_if_needed(message)
        text = (f"Привет, {message.from_user.first_name}! \n"
                "Я — многофункциональный бот. Напиши /help чтобы увидеть команды.")
        # приветственное меню (reply)
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
        markup.add(types.KeyboardButton("Профиль"), types.KeyboardButton(" Настройки"))
        markup.add(types.KeyboardButton("Связаться"), types.KeyboardButton(" Меню"))
        bot.send_message(message.chat.id, text, reply_markup=markup)
    except Exception as e:
        logger.exception("Error in /start")
        bot.send_message(message.chat.id, "Произошла ошибка. Администратор уведомлён.")
        notify_admins_error(e, message)

@bot.message_handler(commands=['help'])
@rate_limited
def cmd_help(message):
    register_user_if_needed(message)
    text = (
        " <b>Команды</b>:\n"
        "/start — запустить бота\n"
        "/help — помощь\n"
        "/menu — главное меню\n"
        "/profile — ваш профиль\n"
        "/settings — настройки\n"
        "/stats — статистика (админ)\n"
    )
    bot.send_message(message.chat.id, text)

@bot.message_handler(commands=['menu'])
@rate_limited
def cmd_menu(message):
    register_user_if_needed(message)
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton(" Профиль", callback_data="menu_profile"),
        types.InlineKeyboardButton(" Настройки", callback_data="menu_settings"),
    )
    markup.add(types.InlineKeyboardButton(" Мои файлы", callback_data="menu_files"))
    bot.send_message(message.chat.id, "Главное меню:", reply_markup=markup)

@bot.message_handler(commands=['profile'])
def cmd_profile(message):
    register_user_if_needed(message)
    user = get_user(message.from_user.id)
    if not user:
        bot.send_message(message.chat.id, "Пользователь не найден.")
        return
    txt = (f" <b>Профиль</b>\n"
           f"Имя: {user['first_name']}\n"
           f"Фамилия: {user['last_name'] or '—'}\n"
           f"Username: @{user['username'] or '—'}\n"
           f"ID: {user['id']}\n"
           f"Lang: {user['lang']}\n"
           f"Settings: {json.dumps(user['settings'], ensure_ascii=False)}")
    bot.send_message(message.chat.id, txt)

@bot.message_handler(commands=['settings'])
def cmd_settings(message):
    register_user_if_needed(message)
    user = get_user(message.from_user.id)
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("Язык / Language", callback_data="set_lang"))
    markup.add(types.InlineKeyboardButton("Тема (light/dark)", callback_data="set_theme"))
    bot.send_message(message.chat.id, "Настройки:", reply_markup=markup)

# ---------------------------
#  Админ команды (рассылка, stats)
# ---------------------------
@bot.message_handler(commands=['stats'])
def cmd_stats(message):
    register_user_if_needed(message)
    user = get_user(message.from_user.id)
    if not user or not user.get("is_admin"):
        bot.send_message(message.chat.id, "Доступ только для админов.")
        return
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users")
    users_count = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM files")
    files_count = cur.fetchone()[0]
    conn.close()
    bot.send_message(message.chat.id, f" Статистика:\nПользователей: {users_count}\nФайлов: {files_count}")

@bot.message_handler(commands=['broadcast'])
def cmd_broadcast(message):
    register_user_if_needed(message)
    user = get_user(message.from_user.id)
    if not user or not user.get("is_admin"):
        bot.send_message(message.chat.id, "Только администратор может отправлять рассылки.")
        return
    bot.send_message(message.chat.id, "Пришлите сообщение для рассылки (текст или медиа). Ожидаю 30 сек.")
    bot.register_next_step_handler(message, process_broadcast)

def process_broadcast(message):
    admin = get_user(message.from_user.id)
    if not admin or not admin.get("is_admin"):
        bot.send_message(message.chat.id, "Вы больше не админ.")
        return
    text = None
    # поддержка текста и медиа в простом виде
    if message.content_type == 'text':
        text = message.text
    else:
        text = " Сообщение от администрации (медиа/файл)."
    # сохраняем в БД
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO broadcasts (admin_id, text, sent_at) VALUES (?, ?, ?)", (admin['id'], text, now_iso()))
    conn.commit()
    conn.close()
    # рассылка (простая: перебор всех пользователей)
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id FROM users")
    rows = cur.fetchall()
    conn.close()
    failed = 0
    for r in rows:
        uid = r[0]
        try:
            if message.content_type == 'text':
                bot.send_message(uid, f" <b>Рассылка</b>\n\n{text}")
            else:
                # для простоты: отправим уведомление вместо медиа
                bot.send_message(uid, f" В администрации отправили медиа: {admin['first_name']}")
            time.sleep(0.05)
        except Exception as e:
            logger.exception(f"Broadcast to {uid} failed")
            failed += 1
    bot.send_message(admin['id'], f"Рассылка завершена. Не удалось доставить: {failed}")

# ---------------------------
#  Обработка callback inline-кнопок
# ---------------------------
@bot.callback_query_handler(func=lambda call: True)
def cq_handler(call):
    try:
        user = get_user(call.from_user.id)
        data = call.data
        logger.info(f"Callback from {call.from_user.id}: {data}")
        # menu callbacks
        if data == "menu_profile":
            bot.answer_callback_query(call.id)
            cmd_profile(call.message)
        elif data == "menu_settings":
            bot.answer_callback_query(call.id)
            cmd_settings(call.message)
        elif data == "menu_files":
            bot.answer_callback_query(call.id)
            show_user_files(call.message)
        elif data == "set_lang":
            show_language_picker(call.message)
        elif data.startswith("lang_"):
            lang = data.split("_", 1)[1]
            set_user_setting(call.from_user.id, "lang", lang)
            bot.answer_callback_query(call.id, f"Язык установлен: {lang}")
            bot.edit_message_text("Язык обновлён.", chat_id=call.message.chat.id, message_id=call.message.message_id)
        elif data == "set_theme":
            show_theme_picker(call.message)
        elif data.startswith("theme_"):
            theme = data.split("_", 1)[1]
            set_user_setting(call.from_user.id, "theme", theme)
            bot.answer_callback_query(call.id, f"Тема: {theme}")
            bot.edit_message_text("Тема обновлена.", chat_id=call.message.chat.id, message_id=call.message.message_id)
        # pagination example: files page_X
        elif data.startswith("files_page_"):
            page = int(data.split("_")[-1])
            send_files_page(call.message, page)
        else:
            bot.answer_callback_query(call.id, "Неизвестная команда.")
    except Exception as e:
        logger.exception("Error in callback handler")
        notify_admins_error(e, call)

# ---------------------------
#  Файлы: загрузка/список/пагинация
# ---------------------------
def save_file_record(file_id, user_id, file_name, ftype):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("INSERT INTO files (file_id, user_id, file_name, type, uploaded_at) VALUES (?, ?, ?, ?, ?)",
                (file_id, user_id, file_name, ftype, now_iso()))
    conn.commit()
    conn.close()

@bot.message_handler(content_types=['document', 'photo', 'video', 'audio'])
def handle_media(message):
    register_user_if_needed(message)
    try:
        uid = message.from_user.id
        if message.content_type == 'document':
            file_info = bot.get_file(message.document.file_id)
            fname = message.document.file_name or f"doc_{int(time.time())}"
            bot.download_file(file_info.file_path)
            save_file_record(message.document.file_id, uid, fname, "document")
            bot.reply_to(message, f"Файл {fname} сохранён.")
        elif message.content_type == 'photo':
            # берем самый большой вариант
            photo = message.photo[-1]
            save_file_record(photo.file_id, uid, f"photo_{photo.file_size}", "photo")
            bot.reply_to(message, "Фото сохранено.")
        elif message.content_type == 'video':
            save_file_record(message.video.file_id, uid, f"video_{int(time.time())}.mp4", "video")
            bot.reply_to(message, "Видео сохранено.")
        elif message.content_type == 'audio':
            save_file_record(message.audio.file_id, uid, f"audio_{int(time.time())}.mp3", "audio")
            bot.reply_to(message, "Аудио сохранено.")
    except Exception as e:
        logger.exception("Error saving media")
        bot.reply_to(message, "Ошибка сохранения файла.")
        notify_admins_error(e, message)

def show_user_files(message):
    uid = message.from_user.id
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, file_name, type, uploaded_at FROM files WHERE user_id = ? ORDER BY uploaded_at DESC", (uid,))
    rows = cur.fetchall()
    conn.close()
    if not rows:
        bot.send_message(message.chat.id, "У вас нет сохранённых файлов.")
        return
    # pagination: по 5
    send_files_page(message, 1)

def send_files_page(message, page=1, per_page=5):
    uid = message.from_user.id
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM files WHERE user_id = ?", (uid,))
    total = cur.fetchone()[0]
    cur.execute("SELECT id, file_name, type, uploaded_at FROM files WHERE user_id = ? ORDER BY uploaded_at DESC LIMIT ? OFFSET ?",
                (uid, per_page, (page-1)*per_page))
    rows = cur.fetchall()
    conn.close()
    text_lines = [f" Ваши файлы (страница {page}/{(total+per_page-1)//per_page}):"]
    for r in rows:
        text_lines.append(f"- {r[1]} ({r[2]}) — {r[3]}")
    markup = types.InlineKeyboardMarkup()
    # кнопки пагинации
    if page > 1:
        markup.add(types.InlineKeyboardButton(" Назад", callback_data=f"files_page_{page-1}"))
    if page * per_page < total:
        markup.add(types.InlineKeyboardButton("Вперёд", callback_data=f"files_page_{page+1}"))
    bot.send_message(message.chat.id, "\n".join(text_lines), reply_markup=markup)

# ---------------------------
#  Настройки: язык, тема
# ---------------------------
def show_language_picker(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("Русский", callback_data="lang_ru"),
               types.InlineKeyboardButton("English", callback_data="lang_en"))
    bot.send_message(message.chat.id, "Выберите язык / Choose language:", reply_markup=markup)

def show_theme_picker(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("Light", callback_data="theme_light"),
               types.InlineKeyboardButton("Dark", callback_data="theme_dark"))
    bot.send_message(message.chat.id, "Выберите тему:", reply_markup=markup)

# ---------------------------
#  Простая обработка текста
# ---------------------------
@bot.message_handler(content_types=['text'])
@rate_limited
def text_handler(message):
    register_user_if_needed(message)
    text = message.text.strip().lower()
    if text in ("привет", "здравствуйте", "hi", "hello"):
        bot.reply_to(message, f"Привет, {message.from_user.first_name}!")
        return
    if text in (" профиль", "профиль"):
        cmd_profile(message)
        return
    if text in (" настройки", "настройки", "/settings"):
        cmd_settings(message)
        return
    if text in (" меню", "меню"):
        cmd_menu(message)
        return
    if text == " связаться":
        bot.send_message(message.chat.id, "Напишите сообщение, и оно будет доставлено администраторам.")
        bot.register_next_step_handler(message, forward_message_to_admins)
        return
    # fallback
    bot.send_message(message.chat.id, "Не понял команду. Напишите /help.")

def forward_message_to_admins(message):
    try:
        text = f"Сообщение от {message.from_user.first_name} (@{message.from_user.username}):\n\n"
        if message.content_type == 'text':
            text += message.text
        else:
            text += f"[{message.content_type}]"
        for aid in ADMIN_IDS:
            try:
                bot.send_message(aid, text)
            except Exception:
                logger.exception(f"Failed to forward to admin {aid}")
        bot.reply_to(message, "Сообщение отправлено администраторам.")
    except Exception as e:
        logger.exception("Error forwarding message to admins")
        bot.reply_to(message, "Ошибка при отправке админу.")
        notify_admins_error(e, message)

# ---------------------------
#  Ошибки: уведомление админов
# ---------------------------
def notify_admins_error(exc, context):
    logger.exception("Notify admins about exception")
    text = f" Exception: {exc}\nContext: {str(context)}"
    for aid in ADMIN_IDS:
        try:
            bot.send_message(aid, text)
        except Exception:
            logger.exception(f"Failed to notify admin {aid}")

# ---------------------------
#  Graceful shutdown (Ctrl+C)
# ---------------------------
def run_bot():
    logger.info("Bot started")
    try:
        bot.infinity_polling(timeout=60, long_polling_timeout=60)
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception as e:
        logger.exception("Bot crashed")
        notify_admins_error(e, "Crash in run_bot")

if __name__ == "__main__":
    run_bot()
