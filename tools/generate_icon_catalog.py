from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from icon_assets import rebuild_catalog_from_icons, save_icon_catalog  # noqa: E402


def build(icon_root: Path, output_csv: Path) -> None:
    rows, summary = rebuild_catalog_from_icons(icon_root)
    save_icon_catalog(output_csv, rows)
    print(f"Wrote {summary['found']} icon records to {output_csv}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: generate_icon_catalog.py EXTRACTED_ICON_ROOT OUTPUT_CSV")
    build(Path(sys.argv[1]), Path(sys.argv[2]))
