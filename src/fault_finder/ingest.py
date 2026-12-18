"""Build a page-level search index over the manuals listed in sources.json.

PDFs are split into pages with pdftotext (one row per page, so every answer
can cite a page). Web pages are cut into sections of about 1,500 characters.

Usage: uv run python -m fault_finder.ingest
"""
import html
import json
import re
import sqlite3
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANUALS = ROOT / "manuals"
DB = ROOT / "index.sqlite"


def sources() -> list[dict]:
    return json.loads((ROOT / "sources.json").read_text())


def pdf_pages(path: Path) -> list[str]:
    text = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                          capture_output=True, text=True, check=True).stdout
    return text.split("\f")


def web_sections(path: Path, size: int = 1500) -> list[str]:
    raw = path.read_text(errors="ignore")
    start = raw.find("<main")
    raw = raw[start:] if start >= 0 else raw
    raw = re.sub(r"(?s)<(script|style|nav|footer|header)\b.*?</\1>", " ", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    text = re.sub(r"\s+", " ", text).strip()
    # Cut at sentence ends near the size limit, so passages read cleanly.
    out, cur = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if len(cur) + len(sentence) > size and cur:
            out.append(cur)
            cur = ""
        cur += sentence + " "
    if cur.strip():
        out.append(cur)
    return out


def clean(t: str) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", t)).strip()


def build() -> None:
    DB.unlink(missing_ok=True)
    db = sqlite3.connect(DB)
    db.execute("CREATE VIRTUAL TABLE pages USING fts5(doc_id UNINDEXED, brand, appliance, page UNINDEXED, kind UNINDEXED, text, tokenize='porter unicode61')")
    total = 0
    for s in sources():
        path = MANUALS / s["file"]
        if not path.exists():
            print(f"  missing: {s['file']}")
            continue
        kind = "pdf" if path.suffix == ".pdf" else "web"
        parts = pdf_pages(path) if kind == "pdf" else web_sections(path)
        rows = [(s["id"], s["brand"], s["appliance"], n, kind, clean(t))
                for n, t in enumerate(parts, start=1) if len(clean(t)) > 40]
        db.executemany("INSERT INTO pages VALUES (?,?,?,?,?,?)", rows)
        total += len(rows)
        print(f"  {s['id']:24} {len(rows):4} {'pages' if kind == 'pdf' else 'sections'}")
    db.commit()
    print(f"Indexed {total} passages from {len(sources())} sources -> {DB.name}")


if __name__ == "__main__":
    build()
