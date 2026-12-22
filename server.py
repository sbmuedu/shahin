import os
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

# --- Web & API Routes ---
@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")

@app.route("/agent", methods=["POST"])
def ask_agent():
    data = request.get_json(silent=True) or {}
    prompt = (data.get("message") or "").strip()
    if not prompt:
        return jsonify({"error": "Message is required"}), 400

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return jsonify({"error": "GEMINI_API_KEY is not set on Render"}), 500

    model_name = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=(
                    "You are Shahin, a helpful AI agent connected to a live TiDB database. "
                    "Use your tools to read, add, update, or delete items whenever asked. "
                    "Keep answers concise and clear."
                ),
                tools=[list_items, create_item, edit_item, remove_item],
            ),
        )
        return jsonify({"reply": response.text})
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
