from __future__ import annotations

import csv
import colorsys
from collections import Counter
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import zipfile

from PIL import Image

from mt2_core import MT2Error, normalise_icon_name


ICON_CATEGORIES = ("attack", "buff", "debuff", "heal")
TAG_CATEGORIES = ("Colour", "Weapon", "Type", "Misc")
TAG_CATEGORY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 &_-]{0,23}")
ICON_CATALOG_COLUMNS = (
    "icon_name", "category", "family", "variant", "primary_color",
    "secondary_color", "brightness", "visual_description", "tags",
)
MAX_ICON_FILES = 5000
MAX_ICON_BYTES = 4 * 1024 * 1024
MAX_TOTAL_ICON_BYTES = 256 * 1024 * 1024

FAMILY_TAGS = {
    "Archer": "ranged,arrow,nature",
    "Assassin": "stealth,blade,poison,shadow",
    "Druid": "druid,nature,animal,plant",
    "Engineer": "technology,mechanical,weapon,gadget",
    "Mage": "magic,spell,elemental,arcane",
    "Paladin": "holy,light,shield,armour",
    "Priest": "holy,healing,light,spirit",
    "Shaman": "elemental,spirit,nature,totem",
    "Warlock": "dark,demonic,curse,magic",
    "Warrior": "weapon,melee,armour",
}

DESCRIPTION_OVERRIDES = {
    "abilityicons/attack/warlock_25.png": "Purple magical spiral rune surrounded by dark energy.",
    "abilityicons/attack/shamanskill_40.png": "Glowing yellow fissure splitting rocky ground.",
    "abilityicons/attack/green_09.png": "Bright green slime or acid projectile on a dark background.",
    "abilityicons/attack/blue_42.png": "Blue-white lightning impact against a deep blue background.",
}

COLOUR_TAGS = {
    "balanced", "black", "blue", "bright", "brown", "cyan", "dark",
    "emerald", "gold", "gray", "green", "grey", "light", "magenta",
    "orange", "pink", "purple", "red", "silver", "violet", "white", "yellow",
}
WEAPON_TAGS = {
    "armour", "arrow", "axe", "blade", "bow", "claw", "dagger", "gun",
    "hammer", "mace", "shield", "spear", "staff", "sword", "wand", "weapon",
}
TYPE_TAGS = {
    "animal", "arcane", "area", "attack", "buff", "curse", "debuff",
    "demonic", "earth", "electric", "elemental", "fire", "heal", "healing",
    "holy", "ice", "lightning", "magic", "mechanical", "melee", "nature",
    "plant", "poison", "projectile", "ranged", "shadow", "spell", "spirit",
    "stealth", "technology", "totem", "water",
}


def infer_tag_category(tag: str) -> str:
    value = tag.strip().casefold()
    if value in COLOUR_TAGS:
        return "Colour"
    if value in WEAPON_TAGS:
        return "Weapon"
    if value in TYPE_TAGS:
        return "Type"
    return "Misc"


def normalise_tag_category(value: str) -> str:
    category = " ".join(str(value).strip().split())
    if not TAG_CATEGORY_PATTERN.fullmatch(category):
        raise MT2Error(
            "Category names must be 1-24 characters and use only letters, numbers, spaces, ampersands, hyphens or underscores."
        )
    return category


def default_icon_cache() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or Path.home())
    return base / "MT2ClassTool" / "icons"


def default_user_catalog() -> Path:
    base = Path(os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "MT2ClassTool" / "MT2_Icon_Catalog.csv"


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
        for path in category_root.iterdir():
            if not path.is_file() or path.suffix.casefold() != ".png":
                continue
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


def _color_name(red: int, green: int, blue: int) -> str:
    hue, saturation, value = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    degrees = hue * 360
    if value < 0.17:
        return "black"
    if saturation < 0.13:
        return "white" if value > 0.82 else "gray"
    if degrees < 15 or degrees >= 345:
        return "red"
    if degrees < 45:
        return "orange"
    if degrees < 70:
        return "yellow"
    if degrees < 165:
        return "green"
    if degrees < 200:
        return "cyan"
    if degrees < 255:
        return "blue"
    if degrees < 290:
        return "purple"
    return "magenta"


def _image_metadata(path: Path) -> tuple[str, str, str]:
    with Image.open(path) as source:
        image = source.convert("RGBA")
        image.thumbnail((48, 48))
        counts: Counter[str] = Counter()
        luminance: list[float] = []
        pixels = image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata()
        for red, green, blue, alpha in pixels:
            if alpha < 32:
                continue
            name = _color_name(red, green, blue)
            counts[name] += 1 if name in {"black", "gray"} else 3
            luminance.append((0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255)
    colors = [name for name, _count in counts.most_common()]
    primary = colors[0] if colors else "unknown"
    secondary = colors[1] if len(colors) > 1 else ""
    average = sum(luminance) / len(luminance) if luminance else 0
    brightness = "dark" if average < 0.32 else "bright" if average > 0.62 else "balanced"
    return primary, secondary, brightness


def catalog_row_from_icon(icon_name: str, path: str | Path) -> dict[str, str]:
    row = generic_icon_metadata(icon_name)
    primary, secondary, brightness = _image_metadata(Path(path))
    row.update({"primary_color": primary, "secondary_color": secondary, "brightness": brightness})
    family = row["family"]
    color_words = primary if not secondary else f"{primary} and {secondary}"
    if family in {"Blue", "Emerald", "Gray", "Green", "Red", "Violet", "Yellow"}:
        description = f"Predominantly {color_words} {row['category'].casefold()} icon, colour-series variant {row['variant']}."
    else:
        description = f"Predominantly {color_words} {row['category'].casefold()} icon from the {family or 'general'} set"
        if row["variant"]:
            description += f", variant {row['variant']}"
        description += "."
    row["visual_description"] = DESCRIPTION_OVERRIDES.get(icon_name, description)
    tags = [row["category"].casefold(), family.casefold(), primary, secondary, brightness]
    tags.extend(FAMILY_TAGS.get(family, "fantasy").split(","))
    row["tags"] = ",".join(dict.fromkeys(tag for tag in tags if tag))
    return row


def rebuild_catalog_from_icons(
    icon_root: str | Path,
    existing_rows: list[dict[str, str]] | None = None,
) -> tuple[list[dict[str, str]], dict[str, object]]:
    icon_files = discover_icon_files(icon_root)
    if not icon_files:
        raise MT2Error("No ability icon PNGs were found in the selected AppData icon folder.")
    existing = {row["icon_name"]: dict(row) for row in (existing_rows or [])}
    rows: list[dict[str, str]] = []
    added: list[str] = []
    preserved = 0
    for icon_name, path in sorted(icon_files.items()):
        if icon_name in existing:
            rows.append({column: existing[icon_name].get(column, "") for column in ICON_CATALOG_COLUMNS})
            preserved += 1
        else:
            try:
                rows.append(catalog_row_from_icon(icon_name, path))
            except OSError as exc:
                raise MT2Error(f"Could not analyse {icon_name}: {exc}") from exc
            added.append(icon_name)
    missing = sorted(set(existing) - set(icon_files))
    return rows, {
        "found": len(icon_files),
        "preserved": preserved,
        "added": added,
        "missing": missing,
    }


def save_icon_catalog(path: str | Path, rows: list[dict[str, str]]) -> None:
    output = Path(path)
    cleaned: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, 2):
        cleaned_row = {column: str(row.get(column, "")).strip() for column in ICON_CATALOG_COLUMNS}
        icon_name = normalise_icon_name(cleaned_row["icon_name"], f"Icon catalogue row {index}")
        if icon_name in seen:
            raise MT2Error(f"Icon catalogue contains a duplicate icon path: {icon_name}")
        seen.add(icon_name)
        category = cleaned_row["category"].casefold()
        if category not in ICON_CATEGORIES:
            raise MT2Error(f"Icon catalogue row {index} has an unsupported category: {cleaned_row['category']}")
        cleaned_row["icon_name"] = icon_name
        cleaned_row["category"] = category.title()
        tags = [tag.strip().casefold() for tag in cleaned_row["tags"].split(",") if tag.strip()]
        if any("," in tag or len(tag) > 32 for tag in tags):
            raise MT2Error(f"Icon catalogue row {index} contains an invalid tag.")
        cleaned_row["tags"] = ",".join(dict.fromkeys(tags))
        cleaned.append(cleaned_row)

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = ""
    try:
        with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8-sig", dir=output.parent, delete=False) as handle:
            temporary_name = handle.name
            writer = csv.DictWriter(handle, fieldnames=ICON_CATALOG_COLUMNS)
            writer.writeheader()
            writer.writerows(cleaned)
        os.replace(temporary_name, output)
    except OSError as exc:
        raise MT2Error(f"Could not save icon catalogue: {exc}") from exc
    finally:
        if temporary_name:
            Path(temporary_name).unlink(missing_ok=True)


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
