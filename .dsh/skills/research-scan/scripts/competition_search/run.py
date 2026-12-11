"""Execute competition_search from a copied skill without installing this package."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from _shared.cli import main

    raise SystemExit(main(expected_capability="competition_search"))
