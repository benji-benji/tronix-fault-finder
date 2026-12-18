# Fault finder

For appliance repair engineers on a call-out. Take a photo of the fault on your phone and get things to try in order, with the manual pages they come from. Every quote in the answer is checked against its source.

**Demo:** [ben-bethell.com/builds/tronix-fault-finder](https://ben-bethell.com/builds/tronix-fault-finder/) shows saved runs on five example photos (Beko, Bosch, Whirlpool). The online demo has no server, so it can't analyse new photos. Run the app below to do that.

## How it works

1. **Look.** Claude reads the photo and the engineer's note. It records the appliance, brand, model and error code, but only what is visible or stated. It then writes search queries in the language a manual uses.
2. **Search.** SQLite full-text search (FTS5, BM25) over every page of the manuals and service sheets. Matches on the exact error code come first, then the best hits for each query in turn. Results stay within the brand when the library has it. Near-identical pages from sister models are kept once.
3. **Answer.** Claude answers using only the retrieved passages. It gives:
   - the most likely fault and job-specific isolation
   - 3 to 6 things to try, quickest and cheapest first, each with what to look for and its sources
   - likely causes, the next move if the steps don't fix it, and a confidence level with a reason
   - any gap, for example when the exact model is not in the library
4. **Check.** Each quote must appear word for word in the passage it cites. The page shows the result for every quote.

Claude is called through Claude Code in headless mode (`claude -p --json-schema`), so each step returns JSON checked against a schema in [`finder.py`](src/fault_finder/finder.py).

| File | Job |
|---|---|
| `sources.json` | The library: each document's brand, appliance and original URL |
| `ingest.py` | Splits PDFs into pages and web pages into sections, then builds `index.sqlite` |
| `finder.py` | Look → search → answer → check. Command line for one photo, or the saved examples |
| `app.py` | Phone-first web app: take or upload a photo, get the answer |
| `view.py`, `static/template.html` | The page, shared by the app and the static demo |
| `export_static.py` | Builds the static demo from the saved example runs |
| `prompts/` | The two system prompts |

## Run it

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), `pdftotext` (poppler) and Claude Code signed in.

Download the documents in `sources.json` into `manuals/` (they are not in this repo), then:

```bash
uv sync
uv run python -m fault_finder.ingest
```

One photo from the command line:

```bash
uv run python -m fault_finder.finder photo.jpg "Bosch dishwasher, E18, second time this week"
```

The app, which works on a phone on the same network and can be added to the home screen:

```bash
uv run uvicorn fault_finder.app:app --host 0.0.0.0 --port 8780
```

Rebuild the saved examples and the static demo:

```bash
uv run python -m fault_finder.finder --examples
uv run python -m fault_finder.export_static site
```
