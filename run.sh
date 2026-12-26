#!/usr/bin/env bash

# ==============================================================================
# Family Personal Finance & Real Estate CFO Hub - Launch Script
# ==============================================================================

set -e

# Navigate to project root directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PORT="${PORT:-8501}"
HOST="${HOST:-localhost}"

echo "=========================================================="
echo "🏦 Starting Family Personal Finance & CFO Hub..."
echo "📍 Project Directory: $SCRIPT_DIR"
echo "🌐 URL: http://${HOST}:${PORT}"
echo "=========================================================="

# Check if port is already in use
if lsof -Pi :${PORT} -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "⚠️  Port ${PORT} is currently in use by PID(s): $(lsof -Pi :${PORT} -sTCP:LISTEN -t | tr '\n' ' ')"
    echo "   Stopping previous instance on port ${PORT}..."
    kill -9 $(lsof -Pi :${PORT} -sTCP:LISTEN -t) 2>/dev/null || true
    sleep 1
fi

# Detect runner: prefer 'uv run' if uv exists, otherwise venv, otherwise global streamlit
if command -v uv >/dev/null 2>&1; then
    echo "🚀 Launching via uv..."
    exec uv run streamlit run app/ui.py --server.port "${PORT}" --server.headless false "$@"
elif [ -f "$SCRIPT_DIR/.venv/bin/streamlit" ]; then
    echo "🚀 Launching via .venv/bin/streamlit..."
    exec "$SCRIPT_DIR/.venv/bin/streamlit" run app/ui.py --server.port "${PORT}" --server.headless false "$@"
elif command -v streamlit >/dev/null 2>&1; then
    echo "🚀 Launching via system streamlit..."
    exec streamlit run app/ui.py --server.port "${PORT}" --server.headless false "$@"
else
    echo "❌ Error: Neither 'uv' nor 'streamlit' could be found."
    echo "   Please install dependencies with: uv sync"
    exit 1
fi
