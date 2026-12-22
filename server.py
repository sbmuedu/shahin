import os
import pymysql
import certifi
from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__)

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

@app.route("/")
def index():
    return send_from_directory(".", "index.html")

@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "shahin-api", "database": "test"})

@app.route("/items", methods=["GET"])
def get_items():
    try:
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT * FROM items ORDER BY id DESC")
                rows = cursor.fetchall()
            return jsonify(rows)
        finally:
            conn.close()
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
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO items (title, details) VALUES (%s, %s)",
                    (title, details),
                )
                new_id = cursor.lastrowid
            conn.commit()
            return jsonify({"message": "Item added", "id": new_id}), 201
        finally:
            conn.close()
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
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "UPDATE items SET title = %s, details = %s WHERE id = %s",
                    (title, details, item_id),
                )
                updated = cursor.rowcount
            conn.commit()
            if updated == 0:
                return jsonify({"error": "Item not found"}), 404
            return jsonify({"message": "Item updated", "id": item_id})
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Failed to update item"}), 500

@app.route("/items/<int:item_id>", methods=["DELETE"])
def delete_item(item_id):
    try:
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("DELETE FROM items WHERE id = %s", (item_id,))
                deleted = cursor.rowcount
            conn.commit()
            if deleted == 0:
                return jsonify({"error": "Item not found"}), 404
            return jsonify({"message": "Item deleted", "id": item_id})
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Failed to delete item"}), 500

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
