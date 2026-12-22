import os
import requests
import pymysql
import certifi
from flask import Flask, jsonify, request, send_from_directory
from google import genai
from google.genai import types

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def get_db_connection():
    host = (os.environ.get("TIDB_HOST") or "").strip().replace("https://", "").replace("http://", "").split(":")[0]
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

# --- AI Agent Database Tools ---
def list_items() -> list:
    """Fetch all items currently saved in the TiDB items table."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id, title, details, CAST(created_at AS CHAR) AS created_at FROM items ORDER BY id DESC")
            return cursor.fetchall()
    finally:
        conn.close()

def create_item(title: str, details: str = "") -> dict:
    """Insert a new item into the TiDB items table."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("INSERT INTO items (title, details) VALUES (%s, %s)", (title, details))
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
            cursor.execute("UPDATE items SET title = %s, details = %s WHERE id = %s", (title, details, item_id))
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
                "You are Shahin, a helpful AI agent connected to a live TiDB database. "
                "Use your tools to read, add, update, or delete items whenever asked. "
                "Keep answers concise and clear."
            ),
            tools=[list_items, create_item, edit_item, remove_item],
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
        tg_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        resp = requests.post(
            tg_url,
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
