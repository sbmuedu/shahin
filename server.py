import os
import mysql.connector
from fastmcp import FastMCP

mcp = FastMCP("MySQL CRUD Server")

def get_db():
    return mysql.connector.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", 4000)),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"],
        ssl_verify_identity=True
    )

@mcp.tool()
def create_item(title: str, details: str) -> str:
    """Create a new record in the MySQL database."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO items (title, details) VALUES (%s, %s)", (title, details))
    conn.commit()
    new_id = cursor.lastrowid
    conn.close()
    return f"Created item with ID {new_id}"

@mcp.tool()
def read_items() -> list[dict]:
    """Read all records from the MySQL database."""
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM items")
    rows = cursor.fetchall()
    conn.close()
    return rows

@mcp.tool()
def update_item(item_id: int, title: str, details: str) -> str:
    """Update an existing record by ID."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE items SET title = %s, details = %s WHERE id = %s", (title, details, item_id))
    conn.commit()
    conn.close()
    return f"Updated item {item_id}"

@mcp.tool()
def delete_item(item_id: int) -> str:
    """Delete a record by ID."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM items WHERE id = %s", (item_id,))
    conn.commit()
    conn.close()
    return f"Deleted item {item_id}"

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    mcp.run(transport="http", host="0.0.0.0", port=port)
