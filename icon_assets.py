from __future__ import annotations

import csv
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import re
import zipfile

from PIL import Image

from mt2_core import MT2Error, normalise_icon_name


ICON_CATEGORIES = ("attack", "buff", "debuff", "heal")
ICON_CATALOG_COLUMNS = (
    "icon_name", "category", "family", "variant", "primary_color",
    "secondary_color", "brightness", "visual_description", "tags",
)
MAX_ICON_FILES = 5000
MAX_ICON_BYTES = 4 * 1024 * 1024
MAX_TOTAL_ICON_BYTES = 256 * 1024 * 1024


def default_icon_cache() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or Path.home())
    return base / "MT2ClassTool" / "icons"


def _archive_icon_name(raw_name: str) -> str | None:
    parts = [part for part in PurePosixPath(raw_name.replace("\\", "/")).parts if part not in {"", "."}]
    lowered = [part.casefold() for part in parts]
    if "abilityicons" not in lowered:
        return None
    index = lowered.index("abilityicons")
    tail = parts[index:]
    if len(tail) != 3 or any(part == ".." for part in tail):
        raise MT2Error(f"Unsafe or unsupported ability icon path in archive: {raw_name}")
    return normalise_icon_name("/".join(tail), "Archive icon path")


def extract_ability_icons(archive_path: str | Path, destination: str | Path | None = None) -> dict[str, object]:
    archive_path = Path(archive_path)
    destination = Path(destination) if destination else default_icon_cache()
    if not zipfile.is_zipfile(archive_path):
        raise MT2Error("Selected file is not a readable ZIP archive. Choose the game's MMORPG.zip file.")

    extracted: list[tuple[str, bytes]] = []
    total_bytes = 0
    try:
        with zipfile.ZipFile(archive_path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                icon_name = _archive_icon_name(info.filename)
                if icon_name is None:
                    continue
                if len(extracted) >= MAX_ICON_FILES:
                    raise MT2Error(f"Archive contains more than {MAX_ICON_FILES} ability icons.")
                if info.file_size > MAX_ICON_BYTES:
                    raise MT2Error(f"Icon {icon_name} exceeds the {MAX_ICON_BYTES // (1024 * 1024)} MiB safety limit.")
                total_bytes += info.file_size
                if total_bytes > MAX_TOTAL_ICON_BYTES:
                    raise MT2Error("Ability icons exceed the extraction safety limit.")
                data = archive.read(info)
                try:
                    with Image.open(BytesIO(data)) as image:
                        image.verify()
                    with Image.open(BytesIO(data)) as image:
                        if image.format != "PNG" or not (1 <= image.width <= 1024 and 1 <= image.height <= 1024):
                            raise ValueError("not a supported PNG dimension")
                except Exception as exc:
                    raise MT2Error(f"Archive icon {icon_name} is not a valid PNG: {exc}") from exc
                extracted.append((icon_name, data))
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise MT2Error(f"Could not read MMORPG.zip: {exc}") from exc

    if not extracted:
        raise MT2Error("No abilityicons/*.png assets were found in the selected archive.")

    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    for icon_name, data in extracted:
        target = (destination / Path(*icon_name.split("/"))).resolve()
        if root not in target.parents:
            raise MT2Error(f"Unsafe extraction target for {icon_name}.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    categories: dict[str, int] = {category: 0 for category in ICON_CATEGORIES}
    for icon_name, _data in extracted:
        categories[icon_name.split("/")[1]] += 1
    return {
        "destination": str(destination),
        "icons": len(extracted),
        "bytes": total_bytes,
        "categories": categories,
    }


def discover_icon_files(icon_root: str | Path) -> dict[str, Path]:
    root = Path(icon_root)
    ability_root = root / "abilityicons"
    if not ability_root.is_dir() and root.name.casefold() == "abilityicons":
        ability_root = root
        root = root.parent
    if not ability_root.is_dir():
        return {}
    found: dict[str, Path] = {}
    for category in ICON_CATEGORIES:
        category_root = ability_root / category
        if not category_root.is_dir():
            continue
        for path in category_root.glob("*.png"):
            try:
                icon_name = normalise_icon_name(f"abilityicons/{category}/{path.name}")
            except MT2Error:
                continue
            found[icon_name] = path
    return found


def load_icon_catalog(path: str | Path) -> list[dict[str, str]]:
    try:
        with open(path, "r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or any(column not in reader.fieldnames for column in ICON_CATALOG_COLUMNS):
                raise MT2Error("Icon catalogue has missing columns.")
            rows = [{column: (row.get(column) or "").strip() for column in ICON_CATALOG_COLUMNS} for row in reader]
    except OSError as exc:
        raise MT2Error(f"Could not read icon catalogue: {exc}") from exc
    for index, row in enumerate(rows, 2):
        row["icon_name"] = normalise_icon_name(row["icon_name"], f"Icon catalogue row {index}")
    return rows


def create_llm_package(
    output_path: str | Path,
    class_csv_path: str | Path,
    catalog_path: str | Path,
    guide_path: str | Path,
    prompt: str,
) -> None:
    inputs = (Path(class_csv_path), Path(catalog_path), Path(guide_path))
    missing = [path.name for path in inputs if not path.is_file()]
    if missing:
        raise MT2Error(f"Cannot create LLM package; missing: {', '.join(missing)}")
    try:
        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as package:
            package.write(inputs[0], "MT2_Class.csv")
            package.write(inputs[1], "MT2_Icon_Catalog.csv")
            package.write(inputs[2], "LLM_GUIDE.md")
            package.writestr("LLM_PROMPT.txt", prompt.rstrip() + "\n")
    except OSError as exc:
        raise MT2Error(f"Could not create LLM package: {exc}") from exc


def generic_icon_metadata(icon_name: str) -> dict[str, str]:
    icon_name = normalise_icon_name(icon_name)
    category = icon_name.split("/")[1]
    stem = Path(icon_name).stem
    match = re.match(r"(.+?)[_-]?(\d+)(?:_nobg)?$", stem, re.IGNORECASE)
    family_key = (match.group(1) if match else stem).replace("skill", "").replace("_", " ").strip().casefold()
    family = {
        "druide": "Druid",
        "shaman": "Shaman",
        "warlock": "Warlock",
        "mage": "Mage",
        "engineer": "Engineer",
        "archer": "Archer",
        "assassin": "Assassin",
        "warrior": "Warrior",
        "paladin": "Paladin",
        "priest": "Priest",
    }.get(family_key, family_key.title())
    variant = match.group(2) if match else ""
    description = f"{category.title()} icon from the {family or 'general'} set"
    if variant:
        description += f", variant {variant}"
    description += "."
    tags = ",".join(filter(None, (category, family.casefold().replace(" ", ","), variant)))
    return {
        "icon_name": icon_name,
        "category": category.title(),
        "family": family,
        "variant": variant,
        "primary_color": "",
        "secondary_color": "",
        "brightness": "",
        "visual_description": description,
        "tags": tags,
    }
