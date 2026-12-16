import os
import hashlib
import datetime
import sqlite3
import threading
from flask import Flask, jsonify
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
PORT = int(os.environ.get("PORT", 8080))
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))

DB_PATH = "keys.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS keys (hash TEXT PRIMARY KEY, expires TEXT, hwid TEXT)""")
    conn.commit()
    conn.close()

def db_get_all():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT hash, expires, hwid FROM keys")
    rows = c.fetchall()
    conn.close()
    return [{"hash": r[0], "expires": r[1], "hwid": r[2]} for r in rows]

def db_add(h, expires, hwid):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO keys (hash, expires, hwid) VALUES (?, ?, ?)", (h, expires, hwid))
    conn.commit()
    conn.close()

def db_del(h):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM keys WHERE hash = ?", (h,))
    conn.commit()
    conn.close()

def db_get(h):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT hash, expires, hwid FROM keys WHERE hash = ?", (h,))
    row = c.fetchone()
    conn.close()
    return {"hash": row[0], "expires": row[1], "hwid": row[2]} if row else None

# --- FLASK ---
app = Flask(__name__)

@app.route("/keys")
def get_keys():
    return jsonify(db_get_all())

@app.route("/")
def health():
    return "OK"

def run_flask():
    app.run(host="0.0.0.0", port=PORT, use_reloader=False)

# --- BOT ---
def is_admin(update: Update) -> bool:
    return ADMIN_ID == 0 or update.effective_user.id == ADMIN_ID

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("➕ Crear Key", callback_data="create")],
        [InlineKeyboardButton("📋 Listar Keys", callback_data="list")],
        [InlineKeyboardButton("🔍 Info de Key", callback_data="info")],
        [InlineKeyboardButton("🗑️ Eliminar Key", callback_data="delete")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(
        "🤖 *JhurgenX Key Manager*\n\nSelecciona una opción:",
        reply_markup=reply_markup,
        parse_mode="Markdown"
    )

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if not is_admin(update):
        await query.edit_message_text("⛔ No autorizado.")
        return

    if data == "create":
        context.user_data["flow"] = "awaiting_key_name"
        await query.edit_message_text("✏️ Escribe el nombre de la key (ej: VIP2026):")

    elif data == "list":
        keys = db_get_all()
        if not keys:
            await query.edit_message_text("📭 No hay keys registradas.")
        else:
            lines = ["📋 *Keys activas:*\n"]
            for k in keys:
                exp = k['expires'] if k['expires'] else "Permanente"
                lines.append(f"• `{k['hash'][:12]}...`\n  Expira: {exp}\n  HWID: {k['hwid'] or 'Libre'}")
            await query.edit_message_text("\n".join(lines), parse_mode="Markdown")

    elif data == "info":
        context.user_data["flow"] = "awaiting_info_key"
        await query.edit_message_text("🔍 Escribe la key que quieres consultar:")

    elif data == "delete":
        context.user_data["flow"] = "awaiting_delete_key"
        await query.edit_message_text("🗑️ Escribe la key que quieres eliminar:")

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("⛔ No autorizado.")
        return

    flow = context.user_data.get("flow")
    text = update.message.text.strip()

    if flow == "awaiting_key_name":
        context.user_data["raw_key"] = text
        context.user_data["flow"] = "awaiting_days"
        keyboard = [
            [InlineKeyboardButton("1 día", callback_data="days_1"),
             InlineKeyboardButton("5 días", callback_data="days_5")],
            [InlineKeyboardButton("7 días", callback_data="days_7"),
             InlineKeyboardButton("15 días", callback_data="days_15")],
            [InlineKeyboardButton("30 días", callback_data="days_30"),
             InlineKeyboardButton("15 minutos", callback_data="minutes_15")],
            [InlineKeyboardButton("Permanente", callback_data="days_perm")],
        ]
        await update.message.reply_text(
            f"Key: `{text}`\n\n¿Duración?",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )

    elif flow == "awaiting_info_key":
        key_hash = hashlib.sha256(text.encode()).hexdigest()
        data = db_get(key_hash)
        if not data:
            await update.message.reply_text("❌ Key no encontrada.")
        else:
            exp = data['expires'] if data['expires'] else "Permanente"
            await update.message.reply_text(
                f"🔍 *Info de la key*\n\n"
                f"Hash: `{data['hash']}`\n"
                f"Expira: {exp}\n"
                f"HWID: {data['hwid'] or 'Libre'}",
                parse_mode="Markdown"
            )
        context.user_data["flow"] = None

    elif flow == "awaiting_delete_key":
        key_hash = hashlib.sha256(text.encode()).hexdigest()
        if db_get(key_hash):
            db_del(key_hash)
            await update.message.reply_text(f"🗑️ Eliminada: `{text}`", parse_mode="Markdown")
        else:
            await update.message.reply_text("❌ Key no encontrada.")
        context.user_data["flow"] = None

    elif flow == "awaiting_hwid":
        hwid = text
        raw_key = context.user_data.get("raw_key")
        days = context.user_data.get("days")
        minutes = context.user_data.get("minutes")
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        if minutes is not None:
            exp_dt = datetime.datetime.now() + datetime.timedelta(minutes=minutes)
            expires = exp_dt.isoformat()
            exp_display = f"{minutes} minutos"
        elif days is None:
            expires = None
            exp_display = "Permanente"
        else:
            expires = (datetime.date.today() + datetime.timedelta(days=days)).isoformat()
            exp_display = f"{days} días"

        db_add(key_hash, expires, hwid)
        await update.message.reply_text(
            f"✅ *Key creada*\n\nKey: `{raw_key}`\nExpira: {exp_display}\nHWID: `{hwid}`",
            parse_mode="Markdown"
        )
        context.user_data.clear()

async def handle_duration_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    days = None
    minutes = None
    if data.startswith("days_"):
        val = data.replace("days_", "")
        days = None if val == "perm" else int(val)
    elif data.startswith("minutes_"):
        minutes = int(data.replace("minutes_", ""))
    context.user_data["days"] = days
    context.user_data["minutes"] = minutes
    raw_key = context.user_data.get("raw_key")
    if minutes is not None:
        exp_dt = datetime.datetime.now() + datetime.timedelta(minutes=minutes)
        exp_display = f"{minutes} minutos (hasta {exp_dt.strftime('%H:%M')})"
    elif days is None:
        exp_display = "Permanente"
    else:
        exp_display = f"{days} días"

    keyboard = [
        [InlineKeyboardButton("✅ Sin HWID (libre)", callback_data="hwid_free")],
        [InlineKeyboardButton("🔗 Vincular HWID", callback_data="hwid_bind")],
    ]
    await query.edit_message_text(
        f"Key: `{raw_key}`\nDuración: {exp_display}\n\n¿Vincular a un HWID?",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown"
    )

async def handle_hwid_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    raw_key = context.user_data.get("raw_key")
    days = context.user_data.get("days")
    minutes = context.user_data.get("minutes")
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
    if minutes is not None:
        exp_dt = datetime.datetime.now() + datetime.timedelta(minutes=minutes)
        expires = exp_dt.isoformat()
        exp_display = f"{minutes} minutos"
    elif days is None:
        expires = None
        exp_display = "Permanente"
    else:
        expires = (datetime.date.today() + datetime.timedelta(days=days)).isoformat()
        exp_display = f"{days} días"

    if data == "hwid_free":
        db_add(key_hash, expires, None)
        await query.edit_message_text(
            f"✅ *Key creada*\n\nKey: `{raw_key}`\nExpira: {exp_display}\nHWID: Libre",
            parse_mode="Markdown"
        )
        context.user_data.clear()
    elif data == "hwid_bind":
        context.user_data["flow"] = "awaiting_hwid"
        await query.edit_message_text("🔗 Escribe el HWID a vincular:")

def run_bot():
    application = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(handle_callback, pattern="^(create|list|info|delete)$"))
    application.add_handler(CallbackQueryHandler(handle_duration_callback, pattern="^(days_|minutes_)"))
    application.add_handler(CallbackQueryHandler(handle_hwid_callback, pattern="^hwid_"))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.run_polling()

if __name__ == "__main__":
    init_db()
    threading.Thread(target=run_flask, daemon=True).start()
    run_bot()