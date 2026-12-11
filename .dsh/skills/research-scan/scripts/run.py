"""Shared CLI entrypoint for inspection and capability routing."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _shared.cli import main

    raise SystemExit(main())
