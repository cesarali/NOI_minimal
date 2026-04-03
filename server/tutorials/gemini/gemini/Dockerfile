# Use Python 3.11 slim image
FROM python:3.11-slim

# Set working directory
WORKDIR /srv

# 1) Copy only the MCP‐server’s requirements.txt (not the repo’s root requirements)
COPY api_service/mcp_server/requirements.txt /srv/requirements.txt

# 2) Copy the entire MCP‐server folder into /srv
COPY api_service/mcp_server /srv

# 3) Install dependencies (PyPI only)
RUN pip install --no-cache-dir -r requirements.txt \
 && python -c "import mcp, fastmcp, fastapi; print('✔️ MCP:', getattr(mcp, '__version__', 'no version')); print('✔️ FastMCP:', getattr(fastmcp, '__version__', 'no version')); print('✔️ FastAPI:', fastapi.__version__)"

# Expose the MCP server port
EXPOSE 6000

# Start the server
CMD ["python", "run_sqlite_server.py"]
