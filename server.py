import os
import pymysql
import certifi
from flask import Flask, jsonify, request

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
def health():
    return jsonify({"status": "ok", "database": "test"})

@app.route("/items", methods=["GET"])
def get_items():
    try:
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT * FROM items")
                rows = cursor.fetchall()
            return jsonify(rows)
        finally:
            conn.close()
    except Exception as e:
        return jsonify({
            "error": str(e),
            "type": type(e).__name__,
            "host_used": os.environ.get("TIDB_HOST"),
            "user_used": os.environ.get("TIDB_USER"),
            "db_used": os.environ.get("TIDB_DB_NAME")
        }), 500

@app.route("/items", methods=["POST"])
def add_item():
    data = request.get_json() or {}
    name = data.get("name")
    description = data.get("description", "")
    if not name:
        return jsonify({"error": "name is required"}), 400

    try:
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO items (name, description) VALUES (%s, %s)",
                    (name, description),
                )
            conn.commit()
            return jsonify({"message": "Item added"}), 201
        finally:
            conn.close()
    except Exception as e:
        return jsonify({"error": str(e), "type": type(e).__name__}), 500

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
