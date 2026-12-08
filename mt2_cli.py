from __future__ import annotations

import argparse
import json

from mt2_core import MAX_SKILLS, MIN_SKILLS, build_card_from_csv, export_card_csv, export_template_csv, validate_card
from icon_assets import default_icon_cache, extract_ability_icons


def main():
    parser = argparse.ArgumentParser(description="MMORPG Tycoon 2 class-card CSV tool")
    commands = parser.add_subparsers(dest="command", required=True)

    template = commands.add_parser("template", help="Export a blank CSV template")
    template.add_argument("csv")
    template.add_argument("--skills", type=int, choices=range(MIN_SKILLS, MAX_SKILLS + 1), default=MAX_SKILLS)

    export = commands.add_parser("export", help="Export the skills in a PNG to CSV")
    export.add_argument("png")
    export.add_argument("csv")

    build = commands.add_parser("build", help="Build a new PNG from a base card and CSV")
    build.add_argument("base_png")
    build.add_argument("csv")
    build.add_argument("output_png")

    validate = commands.add_parser("validate", help="Validate a class PNG and payload header")
    validate.add_argument("png")

    icons = commands.add_parser("icons", help="Extract ability icons from the game's MMORPG.zip")
    icons.add_argument("game_zip")
    icons.add_argument("destination", nargs="?", default=str(default_icon_cache()))

    args = parser.parse_args()
    if args.command == "template":
        export_template_csv(args.csv, args.skills)
        print(f"Created {args.csv}")
    elif args.command == "export":
        export_card_csv(args.png, args.csv)
        print(f"Created {args.csv}")
    elif args.command == "build":
        print(json.dumps(build_card_from_csv(args.base_png, args.csv, args.output_png), indent=2))
    elif args.command == "validate":
        print(json.dumps(validate_card(args.png), indent=2))
    elif args.command == "icons":
        print(json.dumps(extract_ability_icons(args.game_zip, args.destination), indent=2))


if __name__ == "__main__":
    main()
