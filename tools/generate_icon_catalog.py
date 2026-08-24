from __future__ import annotations

import colorsys
import csv
from collections import Counter
from pathlib import Path
import re
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from icon_assets import ICON_CATALOG_COLUMNS, generic_icon_metadata  # noqa: E402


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


def color_name(red: int, green: int, blue: int) -> str:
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


def image_metadata(path: Path) -> tuple[str, str, str]:
    with Image.open(path).convert("RGBA") as image:
        image.thumbnail((48, 48))
        counts: Counter[str] = Counter()
        luminance = []
        pixels = image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata()
        for red, green, blue, alpha in pixels:
            if alpha < 32:
                continue
            name = color_name(red, green, blue)
            weight = 1 if name in {"black", "gray"} else 3
            counts[name] += weight
            luminance.append((0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255)
    colors = [name for name, _count in counts.most_common()]
    primary = colors[0] if colors else "unknown"
    secondary = colors[1] if len(colors) > 1 else ""
    average = sum(luminance) / len(luminance) if luminance else 0
    brightness = "dark" if average < 0.32 else "bright" if average > 0.62 else "balanced"
    return primary, secondary, brightness


def build(icon_root: Path, output_csv: Path) -> None:
    rows = []
    for path in sorted(icon_root.glob("abilityicons/*/*.png")):
        icon_name = path.relative_to(icon_root).as_posix()
        row = generic_icon_metadata(icon_name)
        primary, secondary, brightness = image_metadata(path)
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
        rows.append(row)

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(output_csv, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=ICON_CATALOG_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} icon records to {output_csv}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: generate_icon_catalog.py EXTRACTED_ICON_ROOT OUTPUT_CSV")
    build(Path(sys.argv[1]), Path(sys.argv[2]))
