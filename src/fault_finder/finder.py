"""Photo of a fault -> what it shows -> search the manuals -> grounded answer.

Three steps, each one logged:
1. look:   Claude reads the photo and the engineer's note (structured output).
2. search: full-text search over the indexed manual pages (no model involved).
3. answer: Claude answers from the retrieved passages only, citing them.
Then every citation quote is checked against the passage it claims to come from.

Claude is called through Claude Code in headless mode, held to a JSON schema.

Usage: uv run python -m fault_finder.finder PHOTO "engineer's note"   # any photo
       uv run python -m fault_finder.finder --examples [ID ...]       # saved examples
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "index.sqlite"
OUT = ROOT / "out" / "results.json"
MAX_PASSAGES = 8


class Look(BaseModel):
    appliance: str = Field(description="e.g. dishwasher, washing machine")
    brand: str | None = Field(description="Only if visible or named in the note")
    model_number: str | None = Field(description="Only if readable in the photo")
    error_code: str | None = Field(description="Exactly as shown, e.g. E:07")
    what_the_photo_shows: str = Field(description="One or two plain sentences")
    search_queries: list[str] = Field(min_length=1, max_length=5)


class Point(BaseModel):
    text: str
    sources: list[str] = Field(description="Passage ids, e.g. ['S1', 'S3']")


class Citation(BaseModel):
    id: str = Field(description="Passage id, e.g. S1")
    quote: str = Field(description="Word for word from the passage, at most 25 words")


class Step(BaseModel):
    text: str = Field(description="What to do")
    look_for: str = Field(description="What result to look for and what it means")
    sources: list[str] = Field(description="Passage ids, e.g. ['S1', 'S3']")


class Answer(BaseModel):
    summary: str = Field(description="One sentence: the most likely fault")
    isolation: str = Field(description="One sentence: isolation specific to this job")
    steps: list[Step] = Field(description="Things to try, quickest and cheapest first")
    likely_causes: list[Point]
    if_not_fixed: str = Field(description="Next move if the steps do not clear it")
    confidence: Literal["high", "medium", "low"]
    confidence_reason: str
    coverage_note: str = Field(description="Which documents were used, and any gap (e.g. exact model not in the library)")
    citations: list[Citation]


def claude(prompt: str, system: str, schema: type[BaseModel], read_files: bool = False) -> tuple[BaseModel, dict]:
    """One Claude Code call in headless mode. Returns the validated object and run stats."""
    env = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LANG") if k in os.environ}
    cmd = ["claude", "-p", prompt, "--system-prompt", system,
           "--json-schema", json.dumps(schema.model_json_schema()),
           "--output-format", "json", "--no-session-persistence"]
    cmd += ["--tools", "Read", "--allowedTools", "Read"] if read_files else ["--tools", ""]
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=ROOT, timeout=600)
    out = json.loads(proc.stdout or "{}")
    if out.get("is_error") or not out.get("structured_output"):
        raise RuntimeError(f"Claude Code returned nothing usable: {out.get('result') or proc.stderr[:300]}")
    stats = {"seconds": round(time.time() - t0, 1), "models": list(out.get("modelUsage", {}).keys())}
    return schema.model_validate(out["structured_output"]), stats


STOP = {"the", "and", "for", "with", "error", "code", "not", "does", "doesn", "won", "after", "when", "from"}


def code_terms(text: str) -> list[str]:
    """Error codes match both 'E07' and 'E:07' (the tokenizer splits on the colon)."""
    terms = []
    for letters, num in re.findall(r"\b([A-Za-z]{1,2})\s?:?\s?(\d{1,2})\b", text):
        terms += [f'"{letters}{num}"', f'"{letters} {num}"']
    return terms


def fts_query(text: str, skip: set[str] = frozenset()) -> str:
    words = [w for w in re.findall(r"[A-Za-z]{3,}", text.lower()) if w not in STOP | skip]
    return " OR ".join(dict.fromkeys(code_terms(text) + [f'"{w}"' for w in words]))


def search(look: Look) -> list[dict]:
    """Exact error-code matches first, then the best hits for each query in turn.
    Results are limited to the brand when the library has it. Near-identical pages
    (sister models share most of their manual) are kept once."""
    db = sqlite3.connect(DB)
    sources = {s["id"]: s for s in json.loads((ROOT / "sources.json").read_text())}
    brand = look.brand if look.brand and any(s["brand"].lower() == look.brand.lower() for s in sources.values()) else None
    skip = set(re.findall(r"[a-z]{3,}", f"{look.brand or ''} {look.appliance}".lower()))

    def query(match: str, limit: int) -> list[tuple]:
        where = "pages MATCH ?" + (" AND brand = ?" if brand else "")
        args = [match] + ([brand] if brand else [])
        return db.execute(f"SELECT doc_id, page, kind, text FROM pages WHERE {where} ORDER BY bm25(pages) LIMIT {limit}", args).fetchall()

    rounds: list[tuple[str, list[tuple]]] = []
    if look.error_code and code_terms(look.error_code):
        rounds.append((f"error code {look.error_code}", query(" OR ".join(code_terms(look.error_code)), 3)))
    for q in look.search_queries:
        match = fts_query(q, skip)
        if match:
            rounds.append((q, query(match, 4)))

    picked, seen = [], set()
    for depth in range(4):  # round-robin: best hit of each query, then the second best, ...
        for q, rows in rounds:
            if depth < len(rows) and len(picked) < MAX_PASSAGES:
                doc_id, page, kind, text = rows[depth]
                fingerprint = norm(text)[:400]
                if (doc_id, page) in seen or fingerprint in seen:
                    continue
                seen |= {(doc_id, page), fingerprint}
                picked.append({"doc_id": doc_id, "page": page, "kind": kind, "text": text, "query": q})
    for n, h in enumerate(picked, start=1):
        s = sources[h["doc_id"]]
        h["id"] = f"S{n}"
        h["title"] = s["title"]
        h["url"] = s["url"] + (f"#page={h['page']}" if h["kind"] == "pdf" else "")
    return picked


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def check_citations(answer: Answer, passages: list[dict]) -> list[dict]:
    """A quote counts as verified only if it appears in the passage it cites."""
    by_id = {p["id"]: norm(p["text"]) for p in passages}
    return [{"id": c.id, "quote": c.quote, "verified": bool(norm(c.quote)) and norm(c.quote) in by_id.get(c.id, "")}
            for c in answer.citations]


def diagnose(photo: Path, note: str, log=print) -> dict:
    """Run look -> search -> answer -> check on one photo. The photo must sit inside the repo,
    because Claude Code reads it with its Read tool from the repo folder."""
    rel = Path(photo).resolve().relative_to(ROOT)
    look, look_stats = claude(
        f"Photo: {rel}\nEngineer's note: {note}\n\nRead the photo file, then fill in the form.",
        (ROOT / "prompts" / "look.md").read_text(), Look, read_files=True)
    log(f"  look:   {look.brand} {look.appliance} code={look.error_code} queries={look.search_queries}")

    passages = search(look)
    log(f"  search: {[(p['doc_id'], p['page']) for p in passages]}")

    block = "\n\n".join(f"[{p['id']}] {p['title']}, {'page' if p['kind'] == 'pdf' else 'section'} {p['page']}\n{p['text'][:3500]}" for p in passages)
    answer, answer_stats = claude(
        f"What the photo shows: {look.model_dump_json()}\n\nEngineer's note: {note}\n\nPassages:\n\n{block}",
        (ROOT / "prompts" / "answer.md").read_text(), Answer)
    checks = check_citations(answer, passages)
    log(f"  answer: {answer.confidence}, {sum(c['verified'] for c in checks)}/{len(checks)} quotes verified")

    return {"note": note, "look": look.model_dump(), "passages": passages, "answer": answer.model_dump(),
            "citation_checks": checks, "stats": {"look": look_stats, "answer": answer_stats}}


def print_answer(r: dict) -> None:
    a = r["answer"]
    print(f"\n{a['summary']}\n({a['confidence']} confidence: {a['confidence_reason']})\n\nIsolation: {a['isolation']}\n")
    for n, s in enumerate(a["steps"], start=1):
        print(f"{n}. {s['text']} [{', '.join(s['sources'])}]\n   Look for: {s['look_for']}")
    print(f"\nIf not fixed: {a['if_not_fixed']}\n\nSources:")
    titles = {p["id"]: f"{p['title']}, {'page' if p['kind'] == 'pdf' else 'section'} {p['page']}" for p in r["passages"]}
    for c in r["citation_checks"]:
        print(f"  {c['id']} {titles.get(c['id'], '?')} {'OK' if c['verified'] else 'QUOTE NOT FOUND'}: \"{c['quote']}\"")


def run_examples(only: set[str]) -> None:
    examples = json.loads((ROOT / "examples" / "examples.json").read_text())
    results = json.loads(OUT.read_text()) if OUT.exists() else {}
    for ex in examples:
        if only and ex["id"] not in only:
            continue
        print(ex["id"])
        result = diagnose(ROOT / "examples" / ex["photo"], ex["note"])
        for p in result["passages"]:  # keep page references, not the manufacturers' text
            p.pop("text", None)
        results[ex["id"]] = {**ex, **result}
        OUT.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"Saved {OUT.relative_to(ROOT)}")


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "--examples":
        run_examples(set(args[1:]))
    elif args:
        photo = Path(args[0]).resolve()
        if not photo.is_relative_to(ROOT):  # copy outside photos into the repo so Claude Code can read them
            (ROOT / "uploads").mkdir(exist_ok=True)
            dest = ROOT / "uploads" / photo.name
            dest.write_bytes(photo.read_bytes())
            photo = dest
        print_answer(diagnose(photo, " ".join(args[1:]) or "No note."))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
