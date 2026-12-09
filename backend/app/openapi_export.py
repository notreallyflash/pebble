"""Generate, or check, the committed OpenAPI document ``backend/openapi.json`` (T2 Q8).

    python -m app.openapi_export --write   # regenerate the committed file
    python -m app.openapi_export --check   # exit 1 if the committed file differs

The document is built from ``create_app()`` without settings, credentials or a database (the
lifespan never runs). Output is deterministic: sorted keys, two-space indentation, UTF-8,
LF line endings and one trailing newline. ``--check`` compares the exact bytes.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from app.main import create_app

OPENAPI_PATH: Path = Path(__file__).resolve().parents[1] / "openapi.json"


def render_openapi() -> bytes:
    schema = create_app().openapi()
    text = json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return (text + "\n").encode("utf-8")


def check(path: Path | None = None) -> bool:
    """True when the committed file is byte-for-byte the generated document."""
    target = OPENAPI_PATH if path is None else path
    return target.is_file() and target.read_bytes() == render_openapi()


def write(path: Path | None = None) -> None:
    (OPENAPI_PATH if path is None else path).write_bytes(render_openapi())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openapi_export", description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="regenerate backend/openapi.json")
    mode.add_argument("--check", action="store_true", help="fail if backend/openapi.json differs")
    args = parser.parse_args(argv)
    if args.write:
        write()
        print(f"[openapi] wrote {OPENAPI_PATH.name}")
        return 0
    if check():
        print(f"[openapi] {OPENAPI_PATH.name} is up to date")
        return 0
    print(
        f"[openapi] {OPENAPI_PATH.name} differs from the generated document. "
        "Run `npm run openapi` and commit the result.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
