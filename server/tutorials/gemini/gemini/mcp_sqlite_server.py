import sqlite3
import uvicorn
from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP

def create_sqlite_tool_server(db_path="employees.db") -> FastAPI:
    mcp = FastMCP("Gemini SQLite Tool")

    @mcp.tool()
    def query_data(sql: str) -> str:
        """
        Executes a raw SQL query against the SQLite database and returns the results as a string.
        Also supports introspection like listing tables and column names.
        """
        conn = None
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            cursor.execute(sql)
            rows = cursor.fetchall()

            if cursor.description:
                headers = [desc[0] for desc in cursor.description]
                return "\n".join([str(headers)] + [str(row) for row in rows]) if rows else "No results."
            else:
                return "Query executed successfully. No return rows."

        except Exception as e:
            return f"Error: {e}"
        finally:
            if conn is not None:
                conn.close()

    app = FastAPI()
    @app.post("/mcp-call/{tool_name}")
    async def call(tool_name: str, body: dict):
        return await mcp.call_tool(tool_name, body)

    return app
