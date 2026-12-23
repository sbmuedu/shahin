import os
import asyncio
import imaplib
import smtplib
import email
from email.header import decode_header
from email.mime.text import MIMEText

import requests
import pymysql
import certifi
from flask import Flask, jsonify, request, send_from_directory
from google import genai
from google.genai import types
from telethon import TelegramClient
from telethon.sessions import StringSession

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def get_db_connection():
    host = (
        (os.environ.get("TIDB_HOST") or "")
        .strip()
        .replace("https://", "")
        .replace("http://", "")
        .split(":")[0]
    )
    port = int((os.environ.get("TIDB_PORT") or "4000").strip())
    user = (os.environ.get("TIDB_USER") or "").strip()
    password = (os.environ.get("TIDB_PASSWORD") or "").strip()
    database = (os.environ.get("TIDB_DB_NAME") or "test").strip()

    return pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        ssl={"ca": certifi.where()},
        connect_timeout=10,
        cursorclass=pymysql.cursors.DictCursor,
    )


def is_authorized():
    expected = (os.environ.get("APP_PASSWORD") or "").strip()
    if not expected:
        return True
    provided = (request.headers.get("X-App-Password") or "").strip()
    return provided == expected


@app.before_request
def check_auth():
    if request.path in ["/", "/health", "/telegram"] or request.method == "OPTIONS":
        return None
    if not is_authorized():
        return jsonify({"error": "Unauthorized: Invalid or missing password"}), 401


# --- TiDB Database Tools ---
def list_items() -> list:
    """Fetch all items currently saved in the TiDB items table."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT id, title, details, CAST(created_at AS CHAR) AS created_at "
                "FROM items ORDER BY id DESC"
            )
            return cursor.fetchall()
    finally:
        conn.close()


def create_item(title: str, details: str = "") -> dict:
    """Insert a new item into the TiDB items table."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO items (title, details) VALUES (%s, %s)",
                (title, details),
            )
            new_id = cursor.lastrowid
        conn.commit()
        return {"status": "created", "id": new_id, "title": title}
    finally:
        conn.close()


def edit_item(item_id: int, title: str, details: str = "") -> dict:
    """Update an existing item's title and details by its numeric ID."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE items SET title = %s, details = %s WHERE id = %s",
                (title, details, item_id),
            )
            updated = cursor.rowcount
        conn.commit()
        return {"status": "updated" if updated else "not_found", "id": item_id}
    finally:
        conn.close()


def remove_item(item_id: int) -> dict:
    """Delete an item from the TiDB items table by its numeric ID."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM items WHERE id = %s", (item_id,))
            deleted = cursor.rowcount
        conn.commit()
        return {"status": "deleted" if deleted else "not_found", "id": item_id}
    finally:
        conn.close()


# --- Personal Telegram Tools (Telethon) ---
def read_my_telegram_messages(chat_query: str = "", limit: int = 15) -> list:
    """Read recent messages from your personal Telegram chats, channels, or a specific contact/channel name."""
    api_id_raw = (os.environ.get("TG_API_ID") or "").strip()
    api_hash = (os.environ.get("TG_API_HASH") or "").strip()
    session_str = (os.environ.get("TG_SESSION_STRING") or "").strip()
    if not (api_id_raw and api_hash and session_str):
        return [{"error": "TG_API_ID, TG_API_HASH, or TG_SESSION_STRING is not configured on Render yet."}]

    api_id = int(api_id_raw)

    async def _fetch():
        results = []
        async with TelegramClient(StringSession(session_str), api_id, api_hash) as client:
            if chat_query:
                async for msg in client.iter_messages(chat_query, limit=limit):
                    if msg.text:
                        results.append({
                            "chat": chat_query,
                            "sender_id": msg.sender_id,
                            "date": str(msg.date),
                            "text": msg.text,
                        })
            else:
                async for dialog in client.iter_dialogs(limit=5):
                    async for msg in client.iter_messages(dialog.entity, limit=3):
                        if msg.text:
                            results.append({
                                "chat": dialog.name,
                                "date": str(msg.date),
                                "text": msg.text,
                            })
        return results

    return asyncio.run(_fetch())


def send_telegram_to_target(target: str, text: str) -> dict:
    """Send a summarized message from your personal Telegram account to a @username, phone number, or channel."""
    api_id_raw = (os.environ.get("TG_API_ID") or "").strip()
    api_hash = (os.environ.get("TG_API_HASH") or "").strip()
    session_str = (os.environ.get("TG_SESSION_STRING") or "").strip()
    if not (api_id_raw and api_hash and session_str):
        return {"error": "TG_API_ID, TG_API_HASH, or TG_SESSION_STRING is not configured on Render yet."}

    api_id = int(api_id_raw)

    async def _send():
        async with TelegramClient(StringSession(session_str), api_id, api_hash) as client:
            await client.send_message(target, text)
            return {"status": "sent", "target": target}

    return asyncio.run(_send())


def send_bot_notification(text: str, chat_id: str = "") -> dict:
    """Send a message or summary directly to your Telegram chat via your Telegram Bot."""
    bot_token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    target_chat = (chat_id or os.environ.get("TELEGRAM_ALLOWED_CHAT_ID") or "").strip()
    if not (bot_token and target_chat):
        return {"error": "TELEGRAM_BOT_TOKEN or TELEGRAM_ALLOWED_CHAT_ID is not set."}

    resp = requests.post(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        json={"chat_id": target_chat, "text": text},
        timeout=15,
    )
    if not resp.ok:
        return {"error": f"Telegram API error {resp.status_code}: {resp.text}"}
    return {"status": "sent", "chat_id": target_chat}


# --- Gmail Tools (IMAP / SMTP) ---
def read_recent_emails(limit: int = 5, unread_only: bool = True) -> list:
    """Read recent emails from your Gmail inbox."""
    user = (os.environ.get("GMAIL_USER") or "").strip()
    pw = (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
    if not (user and pw):
        return [{"error": "GMAIL_USER or GMAIL_APP_PASSWORD is not configured on Render yet."}]

    mail = imaplib.IMAP4_SSL("imap.gmail.com", timeout= 15)
    mail.login(user, pw)
    mail.select("inbox")
    criteria = "UNSEEN" if unread_only else "ALL"
    _, data = mail.search(None, criteria)
    mail_ids = data[0].split()[-limit:]
    emails = []
    for num in reversed(mail_ids):
        _, msg_data = mail.fetch(num, "(RFC822)")
        msg = email.message_from_bytes(msg_data[0][1])
        subj_parts = decode_header(msg["Subject"] or "")
        subj, enc = subj_parts[0]
        if isinstance(subj, bytes):
            subj = subj.decode(enc or "utf-8", errors="ignore")
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True)
                    if payload:
                        body = payload.decode("utf-8", errors="ignore")
                    break
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                body = payload.decode("utf-8", errors="ignore")
        emails.append({
            "from": msg.get("From"),
            "subject": subj,
            "date": msg.get("Date"),
            "snippet": body[:1200],
        })
    mail.logout()
    return emails

def send_email_reply(to_email: str, subject: str, body: str) -> dict:
    """Send an email or reply to a recipient over HTTPS."""
    resend_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if not resend_key:
        return {"error": "RESEND_API_KEY is not set on Render. Render free tier blocks outbound SMTP ports 465/587."}

    resp = requests.post(
        "https://resend.com",
        headers={
            "Authorization": f"Bearer {resend_key}",
            "Content-Type": "application/json",
        },
        json={
            "from": "Shahin Agent <onboarding@resend.dev>",
            "to": [to_email],
            "subject": subject,
            "text": body,
        },
        timeout=15,
    )
    if not resp.ok:
        return {"error": f"Email API error {resp.status_code}: {resp.text}"}
    return {"status": "sent", "to": to_email, "subject": subject}

def send_email_reply_old(to_email: str, subject: str, body: str) -> dict:
    """Send an email or reply to a recipient via Gmail."""
    user = (os.environ.get("GMAIL_USER") or "").strip()
    pw = (os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
    if not (user and pw):
        return {"error": "GMAIL_USER or GMAIL_APP_PASSWORD is not configured on Render yet."}

    msg = MIMEText(body, _charset="utf-8")
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to_email

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
        server.login(user, pw)
        server.send_message(msg)
    return {"status": "sent", "to": to_email, "subject": subject}


# --- AI Agent Runner ---
def run_shahin_agent(prompt: str, history: list = None) -> str:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return "Error: GEMINI_API_KEY is not set on Render."

    model_name = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
    contents = []
    for turn in (history or [])[-10:]:
        role = "user" if turn.get("role") == "user" else "model"
        text = (turn.get("text") or "").strip()
        if text:
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=prompt)]))

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_name,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=(
                "You are Shahin, a helpful personal AI agent connected to a live TiDB database, "
                "Gmail, and Telegram. Use your tools to read, add, update, or delete TiDB items, "
                "read and summarize emails or Telegram messages, send summaries to Telegram users/channels "
                "or via your Telegram bot, and reply to emails when requested. Keep answers concise and clear."
            ),
            tools=[
                list_items,
                create_item,
                edit_item,
                remove_item,
                read_my_telegram_messages,
                send_telegram_to_target,
                send_bot_notification,
                read_recent_emails,
                send_email_reply,
            ],
        ),
    )
    return response.text or "Done."


# --- Web, API & Telegram Routes ---
@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "shahin-api", "database": "test"})


@app.route("/telegram", methods=["POST"])
def telegram_webhook():
    bot_token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    allowed_id = (os.environ.get("TELEGRAM_ALLOWED_CHAT_ID") or "").strip()
    update = request.get_json(silent=True) or {}
    message = update.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id") or "")
    text = (message.get("text") or "").strip()

    if not bot_token or not chat_id or not text:
        return jsonify({"ok": True})

    if allowed_id and chat_id != allowed_id:
        reply_text = f"Unauthorized user. Your chat ID is {chat_id}"
    else:
        try:
            reply_text = run_shahin_agent(text)
        except Exception as e:
            reply_text = f"Agent error: {str(e)}"

    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={"chat_id": chat_id, "text": reply_text},
            timeout=15,
        )
        if not resp.ok:
            print("Telegram API error:", resp.status_code, resp.text)
    except Exception as e:
        print("Telegram request exception:", str(e))

    return jsonify({"ok": True})


@app.route("/agent", methods=["POST"])
def ask_agent():
    data = request.get_json(silent=True) or {}
    prompt = (data.get("message") or "").strip()
    history = data.get("history") or []
    if not prompt:
        return jsonify({"error": "Message is required"}), 400
    try:
        reply = run_shahin_agent(prompt, history)
        return jsonify({"reply": reply})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/items", methods=["GET"])
def get_items():
    try:
        return jsonify(list_items())
    except Exception:
        return jsonify({"error": "Failed to fetch items"}), 500


@app.route("/items", methods=["POST"])
def add_item():
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    details = (data.get("details") or "").strip()
    if not title:
        return jsonify({"error": "Field 'title' is required"}), 400
    try:
        res = create_item(title, details)
        return jsonify({"message": "Item added", "id": res["id"]}), 201
    except Exception:
        return jsonify({"error": "Failed to add item"}), 500


@app.route("/items/<int:item_id>", methods=["PUT"])
def update_item(item_id):
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    details = (data.get("details") or "").strip()
    if not title:
        return jsonify({"error": "Field 'title' is required"}), 400
    try:
        res = edit_item(item_id, title, details)
        if res["status"] == "not_found":
            return jsonify({"error": "Item not found"}), 404
        return jsonify({"message": "Item updated", "id": item_id})
    except Exception:
        return jsonify({"error": "Failed to update item"}), 500


@app.route("/items/<int:item_id>", methods=["DELETE"])
def delete_item(item_id):
    try:
        res = remove_item(item_id)
        if res["status"] == "not_found":
            return jsonify({"error": "Item not found"}), 404
        return jsonify({"message": "Item deleted", "id": item_id})
    except Exception:
        return jsonify({"error": "Failed to delete item"}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
