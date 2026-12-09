#!/bin/bash
# Start the DubStage vocal separation API server

cd "$(dirname "$0")"

echo "============================================================"
echo "  DubStage Vocal Separation API Server"
echo "============================================================"
echo

# Check Python
if ! command -v python3 &> /dev/null; then
    echo "[!] Python 3 not found. Please install Python 3.9 or newer."
    exit 1
fi

# Check if venv exists
if [ ! -d "venv" ]; then
    echo "[1/2] Creating virtual environment..."
    python3 -m venv venv || {
        echo "[!] Failed to create virtual environment."
        exit 1
    }
    echo "      Virtual environment created."
fi

# Install base requirements
if [ ! -f "venv/.base_installed" ]; then
    echo "[2/2] Installing base requirements (FastAPI, uvicorn)..."
    ./venv/bin/pip install --upgrade pip --quiet
    ./venv/bin/pip install -r requirements.txt || {
        echo "[!] Failed to install requirements."
        exit 1
    }
    touch venv/.base_installed
    echo "      Base requirements installed."
fi

# Check if demucs is installed
if ! "${DEMUCS_PYTHON:-./venv/bin/python}" -c "import demucs.separate" 2>/dev/null; then
    echo
    echo "[Optional] Demucs not installed."
    echo "    The API will run but /api/separate will return 503."
    echo "    Install vocal separation models? (requires PyTorch, ~2 GB)"
    read -p "    Install now? [y/N] " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        echo "    Installing demucs..."
        ./venv/bin/pip install -r requirements-demucs.txt || {
            echo "[!] Demucs installation failed."
            echo "    API will start without vocal separation support."
        }
    fi
fi

echo
echo "============================================================"
echo "  Starting server on http://${API_HOST:-0.0.0.0}:${API_PORT:-8000}"
echo "  API docs: http://localhost:${API_PORT:-8000}/docs"
echo "============================================================"
echo

./venv/bin/python -m uvicorn app.main:app --host "${API_HOST:-0.0.0.0}" --port "${API_PORT:-8000}"
