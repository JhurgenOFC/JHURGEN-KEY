import os
import hashlib
import datetime
import sqlite3
import threading
from flask import Flask, jsonify
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
PORT = int(os.environ.get("PORT", 8080))
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))

DB_PATH = "keys.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS keys (
            hash TEXT PRIMARY KEY,
            expires TEXT,
            hwid TEXT
        )
    """)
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

# --- FLASK (CORRE EN HILO SECUNDARIO) ---
app = Flask(__name__)

@app.route("/keys")
def get_keys():
    return jsonify(db_get_all())

@app.route("/")
def health():
    return "OK"

def run_flask():
    app.run(host="0.0.0.0", port=PORT, use_reloader=False)

# --- BOT TELEGRAM (CORRE EN HILO PRINCIPAL) ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 *JhurgenX Key Manager*\n\n"
        "Comandos:\n"
        "/add <key> <dias> [hwid] - Crear key\n"
        "/del <key> - Eliminar key\n"
        "/list - Ver keys\n"
        "/info <key> - Detalles de key\n",
        parse_mode="Markdown"
    )

async def add_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if ADMIN_ID and update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ No autorizado.")
        return
    if len(context.args) < 2:
        await update.message.reply_text("Uso: /add <key> <dias> [hwid]")
        return
    raw_key = context.args[0].strip()
    try:
        days = int(context.args[1])
    except ValueError:
        await update.message.reply_text("Días inválidos.")
        return
    hwid = context.args[2].strip() if len(context.args) > 2 else None
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
    expires = (datetime.date.today() + datetime.timedelta(days=days)).isoformat()
    db_add(key_hash, expires, hwid)
    await update.message.reply_text(
        f"✅ Key creada\nKey: `{raw_key}`\nExpira: {expires}\nHWID: {hwid or 'Libre'}",
        parse_mode="Markdown"
    )

async def del_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if ADMIN_ID and update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ No autorizado.")
        return
    if len(context.args) < 1:
        await update.message.reply_text("Uso: /del <key>")
        return
    raw_key = context.args[0].strip()
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
    if db_get(key_hash):
        db_del(key_hash)
        await update.message.reply_text(f"🗑️ Eliminada: `{raw_key}`", parse_mode="Markdown")
    else:
        await update.message.reply_text("❌ No encontrada.")

async def list_keys(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if ADMIN_ID and update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ No autorizado.")
        return
    keys = db_get_all()
    if not keys:
        await update.message.reply_text("No hay keys.")
        return
    lines = ["📋 *Keys:*\n"]
    for k in keys:
        lines.append(f"• `{k['hash'][:10]}...` → {k['expires']} | HWID: {k['hwid'] or 'Libre'}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

async def info_key(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if ADMIN_ID and update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ No autorizado.")
        return
    if len(context.args) < 1:
        await update.message.reply_text("Uso: /info <key>")
        return
    raw_key = context.args[0].strip()
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
    data = db_get(key_hash)
    if not data:
        await update.message.reply_text("❌ No encontrada.")
        return
    await update.message.reply_text(
        f"🔍 Info\nHash: `{data['hash']}`\nExpira: {data['expires']}\nHWID: {data['hwid'] or 'Libre'}",
        parse_mode="Markdown"
    )

if __name__ == "__main__":
    init_db()
    
    # 1. Iniciar Flask en hilo secundario
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    print("Flask iniciado en hilo secundario")
    
    # 2. Iniciar Bot de Telegram en hilo principal (OBLIGATORIO en Python 3.13)
    print("Bot iniciando en hilo principal...")
    application = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("add", add_key))
    application.add_handler(CommandHandler("del", del_key))
    application.add_handler(CommandHandler("list", list_keys))
    application.add_handler(CommandHandler("info", info_key))
    print("Bot polling iniciado")
    application.run_polling()