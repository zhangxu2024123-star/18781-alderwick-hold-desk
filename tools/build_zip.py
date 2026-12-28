"""Build SHA256SUMS.txt (inside 18781/) and the final zip (next to 18781/).

Run from the bundle root with any Python 3:
    python tools/build_zip.py

Excludes .venv/, node_modules/, __pycache__/, .pytest_cache/, data/ and stray temp dirs.
"""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZIP_PATH = ROOT.parent / "18781_alderwick_hold_desk_v1.zip"
HASH_PATH = ROOT.parent / "18781_alderwick_hold_desk_v1.zip.sha256.txt"

EXCLUDED_DIR_NAMES = {".venv", "node_modules", "__pycache__", ".pytest_cache", "data"}
EXCLUDED_DIR_PREFIXES = ("alder-", "runtime-", ".runtime-")


def included(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    for part in rel.parts[:-1]:
        if part in EXCLUDED_DIR_NAMES or part.startswith(EXCLUDED_DIR_PREFIXES):
            return False
    if path.suffix in {".pyc", ".pyo"}:
        return False
    if path.name in {"SHA256SUMS.txt", "thumbs.db", ".DS_Store"}:
        return False
    return path.is_file()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    files = sorted((path for path in ROOT.rglob("*") if included(path)), key=lambda p: p.relative_to(ROOT).as_posix())
    lines = []
    for path in files:
        lines.append(f"{sha256(path)}  {path.relative_to(ROOT).as_posix()}")
    (ROOT / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    files_with_sums = files + [ROOT / "SHA256SUMS.txt"]

    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(files_with_sums, key=lambda p: p.relative_to(ROOT).as_posix()):
            arcname = "18781/" + path.relative_to(ROOT).as_posix()
            archive.write(path, arcname)
    digest = sha256(ZIP_PATH)
    HASH_PATH.write_text(f"{digest}  18781_alderwick_hold_desk_v1.zip\n", encoding="utf-8")
    print(f"files hashed: {len(lines)}")
    print(f"zip: {ZIP_PATH} bytes={ZIP_PATH.stat().st_size} sha256={digest}")
    print(f"hash file: {HASH_PATH}")


if __name__ == "__main__":
    main()
