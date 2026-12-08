"""Build the browser version into artifact/dist/: index.html, style.css and bundle.json.

bundle.json holds every file the page writes into Pyodide's in-browser file system: this package's Python
files and samples, the rule files in config/, and python-docx (pure Python, but not shipped with Pyodide).
The page then imports `fzulg_draft.browser_api`, so the browser runs exactly the code in src/.

    python artifact/build.py
"""

from __future__ import annotations

import base64
import importlib.util
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "artifact"
DIST = HERE / "dist"
PACKAGE = ROOT / "src" / "fzulg_draft"
SKIP_DIRS = {"__pycache__", "templates", "static"}  # the browser page draws its own HTML


def _files() -> list[tuple[Path, str]]:
    """(file on disk, path inside the browser) for everything the page needs."""
    picked: list[tuple[Path, str]] = []
    for path in sorted(PACKAGE.rglob("*")):
        relative = path.relative_to(PACKAGE)
        if path.is_file() and not SKIP_DIRS & set(relative.parts) and path.suffix in {".py", ".json"}:
            picked.append((path, f"src/fzulg_draft/{relative.as_posix()}"))
    for path in sorted((ROOT / "config").glob("*.toml")):
        picked.append((path, f"config/{path.name}"))
    spec = importlib.util.find_spec("docx")
    if spec is None or spec.origin is None:
        raise SystemExit("python-docx is not installed: run `pip install -e .` first")
    docx_dir = Path(spec.origin).parent
    for path in sorted(docx_dir.rglob("*")):
        relative = path.relative_to(docx_dir)
        if path.is_file() and "__pycache__" not in relative.parts and path.suffix != ".pyc":
            picked.append((path, f"lib/docx/{relative.as_posix()}"))
    return picked


def _entry(path: Path, target: str) -> dict[str, str]:
    data = path.read_bytes()
    try:
        return {"path": target, "text": data.decode("utf-8")}
    except UnicodeDecodeError:  # docx's template files (default.docx, a thumbnail)
        return {"path": target, "base64": base64.b64encode(data).decode("ascii")}


def main() -> None:
    DIST.mkdir(exist_ok=True)
    files = [_entry(path, target) for path, target in _files()]
    (DIST / "bundle.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    shutil.copyfile(HERE / "index.html", DIST / "index.html")
    shutil.copyfile(PACKAGE / "web" / "static" / "style.css", DIST / "style.css")
    size = (DIST / "bundle.json").stat().st_size
    print(f"artifact/dist: {len(files)} files bundled ({size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
