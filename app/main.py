"""DubStage REST API for clip-sized Demucs separation jobs."""
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID, uuid4
from time import time

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

app = FastAPI(title="DubStage Vocal Separation API", version="1.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])
logger = logging.getLogger(__name__)
MODELS = {"htdemucs": "Hybrid Transformer Demucs", "htdemucs_ft": "Fine-tuned Hybrid Transformer", "mdx_extra": "MDX Extra"}
# An existing Demucs virtual environment can be shared with the desktop app.
DEMUCS = os.environ.get("DEMUCS_PYTHON", sys.executable)
RESULTS = tempfile.TemporaryDirectory(prefix="dubstage-results-")
SLOTS = BoundedSemaphore(1)
TTL = 3600


def available():
    try:
        return subprocess.run([DEMUCS, "-c", "import demucs.separate"], timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


DEMUCS_AVAILABLE = available()


@app.get("/")
def root():
    return {"name": app.title, "version": app.version, "docs": "/docs"}


@app.get("/api/health")
def health():
    return {"status": "healthy", "demucs_available": DEMUCS_AVAILABLE, "models_loaded": False}


@app.get("/api/models")
def models():
    if not DEMUCS_AVAILABLE:
        raise HTTPException(503, "Demucs is not installed on this server.")
    return {"models": [{"name": name, "description": desc, "stems": 4} for name, desc in MODELS.items()]}


@app.post("/api/separate")
def separate(file: UploadFile = File(...), model: str = Form("htdemucs"), output_format: str = Form("wav")):
    if not DEMUCS_AVAILABLE:
        raise HTTPException(503, "Demucs is not installed on this server.")
    if model not in MODELS or output_format != "wav":
        raise HTTPException(422, "Choose a listed model and WAV output.")
    if not SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Server is separating another clip. Try again shortly.")
    try:
        root_dir = Path(RESULTS.name)
        for previous in root_dir.iterdir():
            if previous.stat().st_mtime < time() - TTL:
                shutil.rmtree(previous)
        job = str(uuid4())
        with tempfile.TemporaryDirectory(dir=root_dir) as tmp:
            work = Path(tmp)
            source = work / "clip.wav"
            with source.open("wb") as dest:
                shutil.copyfileobj(file.file, dest)
            subprocess.run([DEMUCS, "-m", "demucs.separate", "-n", model, "--two-stems", "vocals",
                            "-o", str(work), str(source)], check=True, timeout=1800)
            stems = work / model / "clip"
            (stems / "no_vocals.wav").rename(stems / "instrumental.wav")
            if not (stems / "vocals.wav").is_file():
                raise OSError("Missing vocals")
            stems.rename(root_dir / job)
        return {"status": "success", "stems": {name: f"/api/results/{job}/{name}.wav" for name in ("vocals", "instrumental")}}
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "Separation timed out.") from exc
    except (subprocess.CalledProcessError, OSError) as exc:
        logger.exception("Demucs failed")
        raise HTTPException(500, "Demucs could not separate this clip. Check audio and server log.") from exc
    finally:
        SLOTS.release()


@app.get("/api/results/{job}/{stem}.wav")
def download(job: UUID, stem: str):
    path = Path(RESULTS.name) / str(job) / f"{stem}.wav"
    if stem not in ("vocals", "instrumental") or not path.is_file() or path.stat().st_mtime < time() - TTL:
        raise HTTPException(404, "Stem unavailable or expired.")
    return FileResponse(path, media_type="audio/wav")
