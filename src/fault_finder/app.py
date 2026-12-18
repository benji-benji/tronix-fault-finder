"""Local web app: upload a photo from a call-out and get things to try, with sources.

Usage: uv run uvicorn fault_finder.app:app --port 8780
"""
import json
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .finder import diagnose
from .view import ROOT, render, to_view

UPLOADS = ROOT / "uploads"
UPLOADS.mkdir(exist_ok=True)
ALLOWED = {".jpg", ".jpeg", ".png", ".webp", ".heic"}

app = FastAPI(title="Fault finder")
app.mount("/examples", StaticFiles(directory=ROOT / "examples"), name="examples")
app.mount("/uploads", StaticFiles(directory=UPLOADS), name="uploads")


APP_FILES = ["manifest.webmanifest", "icon-180.png", "icon-192.png", "icon-512.png"]


@app.get("/{name}", include_in_schema=False)
def app_file(name: str) -> FileResponse:
    if name not in APP_FILES:
        raise HTTPException(404)
    return FileResponse(ROOT / "static" / name)


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    out = ROOT / "out" / "results.json"
    results = json.loads(out.read_text()) if out.exists() else {}
    examples = json.loads((ROOT / "examples" / "examples.json").read_text())
    items = [to_view(results[e["id"]], f"examples/{e['photo']}", e["id"], e["label"]) for e in examples if e["id"] in results]
    return render(items, live=True)


@app.post("/api/diagnose")
def api_diagnose(photo: UploadFile = File(...), note: str = Form("")) -> dict:
    ext = Path(photo.filename or "").suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(400, f"Photo must be one of {sorted(ALLOWED)}")
    name = f"{uuid.uuid4().hex[:12]}{ext}"
    path = UPLOADS / name
    path.write_bytes(photo.file.read())
    result = diagnose(path, note.strip() or "No note.", log=lambda *_: None)
    return to_view(result, f"uploads/{name}", name)
