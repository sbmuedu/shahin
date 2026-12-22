import os
import ssl
import pymysql
from flask import Flask, jsonify, request

app = Flask(__name__)

def get_db_connection():
    ssl_ctx = ssl.create_default_context()
    return pymysql.connect(
        host=os.environ.get("TIDB_HOST"),
        port=int(os.environ.get("TIDB_PORT", 4000)),
        user=os.environ.get("TIDB_USER"),
        password=os.environ.get("TIDB_PASSWORD"),
        database=os.environ.get("TIDB_DB_NAME", "test"),
        ssl=ssl_ctx,
        cursorclass=pymysql.cursors.DictCursor,
    )

@app.route("/")
def health():
    return jsonify({"status": "ok", "database": "test"})

@app.route("/items", methods=["GET"])
def get_items():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM items")
            rows = cursor.fetchall()
        return jsonify(rows)
    finally:
        conn.close()

@app.route("/items", methods=["POST"])
def add_item():
    data = request.get_json()
    name = data.get("name")
    description = data.get("description", "")
    if not name:
        return jsonify({"error": "name is required"}), 400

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

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
