"""Export the saved example runs as one static demo page plus resized photos.

The static page cannot analyse new photos (there is no server behind it).
Run the local app (fault_finder.app) for that.

Usage: uv run python -m fault_finder.export_static OUT_DIR
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from .view import ROOT, render, to_view


def build(out_dir: Path) -> None:
    results = json.loads((ROOT / "out" / "results.json").read_text())
    examples = json.loads((ROOT / "examples" / "examples.json").read_text())
    (out_dir / "photos").mkdir(parents=True, exist_ok=True)
    items = []
    for ex in examples:
        if ex["id"] not in results:
            continue
        photo = f"photos/{ex['id']}.jpg"
        subprocess.run(["sips", "-Z", "900", "-s", "format", "jpeg", "-s", "formatOptions", "80",
                        str(ROOT / "examples" / ex["photo"]), "--out", str(out_dir / photo)],
                       check=True, capture_output=True)
        items.append(to_view(results[ex["id"]], photo, ex["id"], ex["label"]))
    for name in ["manifest.webmanifest", "icon-180.png", "icon-192.png", "icon-512.png"]:
        shutil.copy(ROOT / "static" / name, out_dir / name)
    (out_dir / "index.html").write_text(render(items, live=False))
    print(f"Wrote {out_dir / 'index.html'} with {len(items)} examples")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site")
