"""The shape the page renders, shared by the local app and the static export.

Only what the page shows leaves the pipeline: the look, the answer, citation
quotes (at most 25 words each) and a link to each source page. Full manual
text stays local.
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def to_view(result: dict, photo_url: str, item_id: str, label: str = "") -> dict:
    return {
        "id": item_id, "label": label, "note": result["note"], "photo": photo_url,
        "look": result["look"], "answer": result["answer"], "citation_checks": result["citation_checks"],
        "passages": [{k: p[k] for k in ("id", "title", "url", "page", "kind")} for p in result["passages"]],
        "stats": result["stats"],
    }


def library() -> dict:
    sources = json.loads((ROOT / "sources.json").read_text())
    passages = sqlite3.connect(ROOT / "index.sqlite").execute("SELECT count(*) FROM pages").fetchone()[0]
    return {"docs": len(sources), "passages": passages, "brands": sorted({s["brand"] for s in sources})}


def render(items: list[dict], live: bool) -> str:
    data = json.dumps({"results": items, "library": library()}, ensure_ascii=False).replace("</", "<\\/")
    html = (ROOT / "static" / "template.html").read_text()
    return html.replace("/*DATA*/", data).replace("/*LIVE*/", "true" if live else "false")
