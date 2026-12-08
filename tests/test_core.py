import csv
from io import BytesIO
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

import mt2_core as core_module

from mt2_core import (
    ABILITY_DESCRIPTION_MAX_BYTES,
    ABILITY_NAME_MAX_BYTES,
    ANIMATIONS,
    CAST_TIMES,
    CHARACTER_DESCRIPTION_MAX_BYTES,
    CHARACTER_NAME_MAX_BYTES,
    CHARACTER_TAGLINE_MAX_BYTES,
    COOLDOWNS,
    ELEMENTS,
    MT2Error,
    build_card_from_csv,
    build_card_from_document,
    extract_document,
    export_card_csv,
    export_template_csv,
    read_card,
    read_document_csv,
    validate_card,
    validate_document,
    write_document_csv,
    normalise_icon_name,
)
from icon_assets import (
    ICON_CATALOG_COLUMNS, TAG_CATEGORIES, create_llm_package, discover_icon_files,
    extract_ability_icons, load_icon_catalog, rebuild_catalog_from_icons,
    save_icon_catalog, infer_tag_category, normalise_tag_category,
)


class CoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.card = os.environ.get("MT2_TEST_CARD")

    def require_card(self):
        if not self.card:
            self.skipTest("Set MT2_TEST_CARD to a known-good exported PNG")

    def test_confirmed_text_limits_accept_exact_maximums(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "limits.csv"
            export_template_csv(csv_path)
            document = read_document_csv(csv_path)
            document.character.update({
                "character_name": "s" * CHARACTER_NAME_MAX_BYTES,
                "character_tagline": "s" * CHARACTER_TAGLINE_MAX_BYTES,
                "character_description": "A sacred warrior who combines armour, healing, protective blessings, and radiant judgment. Paladins can lead a party as a tank or support while remaining exceptionally dependable during solo adventure",
            })
            document.skills[0]["name"] = "s" * ABILITY_NAME_MAX_BYTES
            document.skills[0]["description"] = "s" * ABILITY_DESCRIPTION_MAX_BYTES
            self.assertEqual(len(document.character["character_description"].encode("utf-8")), CHARACTER_DESCRIPTION_MAX_BYTES)
            validate_document(document)

    def test_confirmed_text_limits_reject_one_extra_byte(self):
        character_cases = (
            ("character_name", CHARACTER_NAME_MAX_BYTES),
            ("character_tagline", CHARACTER_TAGLINE_MAX_BYTES),
            ("character_description", CHARACTER_DESCRIPTION_MAX_BYTES),
        )
        for field, maximum in character_cases:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                csv_path = Path(directory) / "limits.csv"
                export_template_csv(csv_path)
                document = read_document_csv(csv_path)
                document.character[field] = "s" * (maximum + 1)
                with self.assertRaisesRegex(MT2Error, rf"maximum is {maximum}"):
                    validate_document(document)
        skill_cases = (("name", ABILITY_NAME_MAX_BYTES), ("description", ABILITY_DESCRIPTION_MAX_BYTES))
        for field, maximum in skill_cases:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                csv_path = Path(directory) / "limits.csv"
                export_template_csv(csv_path)
                document = read_document_csv(csv_path)
                document.skills[0][field] = "s" * (maximum + 1)
                with self.assertRaisesRegex(MT2Error, rf"maximum is {maximum}"):
                    validate_document(document)

    def test_card_csv_round_trip_preserves_record(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "skills.csv"
            png_path = Path(directory) / "roundtrip.png"
            export_card_csv(self.card, csv_path)
            build_card_from_csv(self.card, csv_path, png_path)
            self.assertEqual(read_card(self.card).record, read_card(png_path).record)
            self.assertTrue(validate_card(png_path)["header_matches_payload"])

    def test_every_supported_skill_count_round_trips_from_a_one_skill_card(self):
        base = Path(__file__).resolve().parents[1] / "Cards" / "Template.png"
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "skills.csv"
            one_skill_card = Path(directory) / "one-skill.png"
            output_png = Path(directory) / "output.png"
            export_template_csv(csv_path, 1)
            build_card_from_csv(base, csv_path, one_skill_card)

            for count in range(1, core_module.MAX_SKILLS + 1):
                with self.subTest(count=count):
                    export_template_csv(csv_path, count)
                    expected = read_document_csv(csv_path)
                    build_card_from_csv(one_skill_card, csv_path, output_png)
                    result = validate_card(output_png)
                    self.assertEqual(result["skills"], count)
                    self.assertTrue(result["header_matches_payload"])
                    export_card_csv(output_png, csv_path)
                    actual = read_document_csv(csv_path)
                    self.assertEqual([row["slot"] for row in actual.skills], [str(i) for i in range(1, count + 1)])
                    self.assertEqual([row["name"] for row in actual.skills], [row["name"] for row in expected.skills])
                    _, abilities, _ = core_module._split_abilities(read_card(output_png).record)
                    self.assertEqual([core_module._read_scalar(ability, "displaySlot") for ability in abilities], list(range(count)))

    def test_png_ability_count_must_match_its_records(self):
        base = Path(__file__).resolve().parents[1] / "Cards" / "Template.png"
        record = bytearray(read_card(base).record)
        signature = core_module.signature("ability")
        offset = record.index(signature) + len(signature)
        struct.pack_into(">Q", record, offset, 1)
        with self.assertRaisesRegex(MT2Error, "ability records do not match"):
            core_module._split_abilities(bytes(record))

    def test_csv_rejects_invalid_skill_counts_and_slots(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "skills.csv"
            export_template_csv(csv_path, 2)
            with csv_path.open(newline="", encoding="utf-8-sig") as handle:
                reader = csv.DictReader(handle)
                rows = list(reader)
                columns = reader.fieldnames
            metadata, skills = rows[:-2], rows[-2:]
            cases = {
                "no skills": [],
                "too many skills": skills * 7,
                "missing slot": [{**skills[0], "slot": "3"}, skills[1]],
                "duplicate slot": [skills[0], skills[0]],
            }
            for name, invalid_skills in cases.items():
                with self.subTest(name=name):
                    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
                        writer = csv.DictWriter(handle, fieldnames=columns)
                        writer.writeheader()
                        writer.writerows(metadata + invalid_skills)
                    with self.assertRaises(MT2Error):
                        read_document_csv(csv_path)

    def test_icon_name_round_trip_and_confirmed_change(self):
        first = Path("upload/Dreadknight.png")
        second = Path("upload/Dreadknight1.png")
        if not first.is_file() or not second.is_file():
            self.skipTest("Dreadknight icon comparison cards are not available")
        original = extract_document(first)
        changed = extract_document(second)
        self.assertEqual(original.skills[0]["icon_name"], "abilityicons/attack/warlock_25.png")
        self.assertEqual(changed.skills[0]["icon_name"], "abilityicons/attack/shamanskill_40.png")
        self.assertEqual(original.skills[1:], changed.skills[1:])
        original.character["character_name"] = changed.character["character_name"]
        original.skills[0]["icon_name"] = changed.skills[0]["icon_name"]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "icon-change.png"
            build_card_from_document(first, original, output)
            self.assertEqual(read_card(output).record, read_card(second).record)

    def test_old_schema_v2_without_icon_column_preserves_base_icon(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "old-v2.csv"
            export_template_csv(csv_path)
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                rows = list(reader)
                fields = [field for field in (reader.fieldnames or []) if field != "icon_name"]
            with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
            document = read_document_csv(csv_path)
            self.assertTrue(all(skill["icon_name"] == "" for skill in document.skills))

    def test_invalid_icon_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "invalid-icon.csv"
            export_template_csv(csv_path)
            document = read_document_csv(csv_path)
            document.skills[0]["icon_name"] = "../../outside.png"
            with self.assertRaisesRegex(MT2Error, "abilityicons/attack"):
                validate_document(document)

    def test_unknown_well_formed_icon_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "unknown-icon.csv"
            export_template_csv(csv_path)
            document = read_document_csv(csv_path)
            document.skills[0]["icon_name"] = "abilityicons/attack/not_a_real_icon_999.png"
            with self.assertRaisesRegex(MT2Error, "not listed"):
                validate_document(document)

    def test_game_zip_extracts_only_valid_local_ability_icons(self):
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "MMORPG.zip"
            cache = Path(directory) / "cache"
            image_data = BytesIO()
            Image.new("RGBA", (128, 128), (120, 40, 200, 255)).save(image_data, format="PNG")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("game/data/abilityicons/attack/test_01.png", image_data.getvalue())
                archive.writestr("game/data/unrelated/readme.txt", "ignored")
            result = extract_ability_icons(archive_path, cache)
            self.assertEqual(result["icons"], 1)
            icons = discover_icon_files(cache)
            self.assertEqual(set(icons), {"abilityicons/attack/test_01.png"})

    def test_game_zip_rejects_ability_icon_path_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "MMORPG.zip"
            image_data = BytesIO()
            Image.new("RGBA", (32, 32), (255, 255, 255, 255)).save(image_data, format="PNG")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("abilityicons/attack/../../outside.png", image_data.getvalue())
            with self.assertRaisesRegex(MT2Error, "Unsafe"):
                extract_ability_icons(archive_path, Path(directory) / "cache")

    def test_bundled_icon_catalog_has_all_confirmed_assets(self):
        catalog_path = Path(__file__).resolve().parents[1] / "MT2_Icon_Catalog.csv"
        rows = load_icon_catalog(catalog_path)
        self.assertEqual(len(rows), 578)
        categories = {row["category"] for row in rows}
        self.assertEqual(categories, {"Attack", "Buff", "Debuff", "Heal"})
        by_name = {row["icon_name"]: row for row in rows}
        self.assertIn("purple magical spiral", by_name["abilityicons/attack/warlock_25.png"]["visual_description"].casefold())

    def test_icon_catalog_tag_edit_preserves_schema_and_rows(self):
        catalog_path = Path(__file__).resolve().parents[1] / "MT2_Icon_Catalog.csv"
        rows = load_icon_catalog(catalog_path)
        rows[0]["tags"] = "attack,dark,sword,lightning"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "MT2_Icon_Catalog.csv"
            save_icon_catalog(output, rows)
            saved = load_icon_catalog(output)
            self.assertEqual(len(saved), 578)
            self.assertEqual(tuple(saved[0]), ICON_CATALOG_COLUMNS)
            self.assertEqual(saved[0]["tags"], "attack,dark,sword,lightning")
            self.assertTrue(output.read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_icon_catalog_rejects_duplicate_paths(self):
        catalog_path = Path(__file__).resolve().parents[1] / "MT2_Icon_Catalog.csv"
        rows = load_icon_catalog(catalog_path)
        rows[1]["icon_name"] = rows[0]["icon_name"]
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(MT2Error, "duplicate icon path"):
                save_icon_catalog(Path(directory) / "duplicate.csv", rows)

    def test_catalog_rebuild_finds_new_icons_and_preserves_manual_tags(self):
        catalog_path = Path(__file__).resolve().parents[1] / "MT2_Icon_Catalog.csv"
        existing = load_icon_catalog(catalog_path)[:2]
        existing[0]["tags"] = "attack,dark,sword,manually-reviewed"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first_path = root / Path(*existing[0]["icon_name"].split("/"))
            first_path.parent.mkdir(parents=True)
            Image.new("RGBA", (128, 128), (30, 30, 30, 255)).save(first_path)
            new_path = root / "abilityicons" / "attack" / "new_sword_99.PNG"
            Image.new("RGBA", (128, 128), (30, 120, 240, 255)).save(new_path, format="PNG")
            rows, summary = rebuild_catalog_from_icons(root, existing)
            by_name = {row["icon_name"]: row for row in rows}
            self.assertEqual(summary["found"], 2)
            self.assertEqual(summary["preserved"], 1)
            self.assertEqual(summary["added"], ["abilityicons/attack/new_sword_99.PNG"])
            self.assertEqual(summary["missing"], [existing[1]["icon_name"]])
            self.assertEqual(by_name[existing[0]["icon_name"]]["tags"], "attack,dark,sword,manually-reviewed")
            self.assertEqual(by_name["abilityicons/attack/new_sword_99.PNG"]["primary_color"], "blue")

    def test_custom_appdata_catalog_allows_new_icon_paths(self):
        catalog_path = Path(__file__).resolve().parents[1] / "MT2_Icon_Catalog.csv"
        row = load_icon_catalog(catalog_path)[0]
        row["icon_name"] = "abilityicons/attack/newly_discovered_584.png"
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"APPDATA": directory}):
            custom = Path(directory) / "MT2ClassTool" / "MT2_Icon_Catalog.csv"
            save_icon_catalog(custom, [row])
            core_module._KNOWN_ICON_NAMES = None
            self.assertEqual(
                normalise_icon_name(row["icon_name"], require_known=True),
                row["icon_name"],
            )
        core_module._KNOWN_ICON_NAMES = None

    def test_tag_category_inference_covers_requested_groups(self):
        self.assertEqual(TAG_CATEGORIES, ("Colour", "Weapon", "Type", "Misc"))
        expected = {
            "dark": "Colour",
            "light": "Colour",
            "sword": "Weapon",
            "axe": "Weapon",
            "arrow": "Weapon",
            "lightning": "Type",
            "warlock": "Misc",
        }
        for tag, category in expected.items():
            with self.subTest(tag=tag):
                self.assertEqual(infer_tag_category(tag), category)

    def test_custom_tag_category_names_are_normalised_and_limited(self):
        self.assertEqual(normalise_tag_category("  Creature   Theme  "), "Creature Theme")
        self.assertEqual(normalise_tag_category("Damage & Healing"), "Damage & Healing")
        with self.assertRaisesRegex(MT2Error, "1-24 characters"):
            normalise_tag_category("invalid/category")
        with self.assertRaisesRegex(MT2Error, "1-24 characters"):
            normalise_tag_category("x" * 25)

    def test_llm_package_contains_metadata_but_no_game_artwork(self):
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            class_csv = Path(directory) / "class.csv"
            package_path = Path(directory) / "package.zip"
            export_template_csv(class_csv)
            create_llm_package(
                package_path,
                class_csv,
                project / "MT2_Icon_Catalog.csv",
                project / "LLM_GUIDE.md",
                "Edit this class safely.",
            )
            with zipfile.ZipFile(package_path) as package:
                names = set(package.namelist())
                self.assertEqual(names, {"MT2_Class.csv", "MT2_Icon_Catalog.csv", "LLM_GUIDE.md", "LLM_PROMPT.txt"})
                self.assertFalse(any(name.casefold().endswith(".png") for name in names))

    def test_changed_record_updates_length_header(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "skills.csv"
            png_path = Path(directory) / "changed.png"
            export_card_csv(self.card, csv_path)
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            skill = next(row for row in rows if row["record_type"] == "SKILL")
            skill["description"] = "A deliberately longer description used to change compressed payload length."
            with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            result = build_card_from_csv(self.card, csv_path, png_path)
            self.assertEqual(result["compressed_bytes"], result["declared_bytes"])
            self.assertTrue(validate_card(png_path)["header_matches_payload"])

    def test_conflicting_effect_pair_is_rejected(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "skills.csv"
            png_path = Path(directory) / "bad.png"
            export_template_csv(csv_path)
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            skill = next(row for row in rows if row["record_type"] == "SKILL")
            skill["effect_2_type"] = "Heal"
            skill["effect_2_value"] = "1"
            skill["effect_2_duration"] = "0"
            with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaises(MT2Error):
                build_card_from_csv(self.card, csv_path, png_path)

    def test_character_fields_round_trip_and_change(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            png_path = Path(directory) / "changed_character.png"
            document = extract_document(self.card)
            document.character.update({
                "character_name": "Priest Test",
                "character_tagline": "Light answers the faithful.",
                "character_description": "A dedicated healer who protects allies and punishes the undead.",
                "health": "30", "mana": "40", "rage": "5", "speed": "6",
            })
            build_card_from_document(self.card, document, png_path)
            changed = extract_document(png_path)
            self.assertEqual(changed.character, document.character)
            self.assertTrue(validate_card(png_path)["header_matches_payload"])

    def test_schema_v2_has_schema_character_and_twelve_skills(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "class.csv"
            write_document_csv(csv_path, extract_document(self.card))
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["record_type"] for row in rows[:2]], ["SCHEMA", "CHARACTER"])
            self.assertIn("character_tagline", rows[0])
            self.assertIn("character_description", rows[0])
            self.assertEqual(sum(row["record_type"] == "REFERENCE" for row in rows), 3)
            self.assertEqual(sum(row["record_type"] == "SKILL" for row in rows), 12)
            self.assertEqual(read_document_csv(csv_path).character["character_name"], "Mage")

    def test_effect_reference_rows_cover_every_dropdown_effect(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "class.csv"
            export_template_csv(csv_path)
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            references = [row for row in rows if row["record_type"] == "REFERENCE"]
            names = {
                row[f"effect_{index}_type"]
                for row in references
                for index in range(1, 9)
                if row[f"effect_{index}_type"]
            }
            from mt2_core import EFFECT_TO_INTERNAL
            self.assertEqual(names, set(EFFECT_TO_INTERNAL))

    def test_confirmed_animation_and_element_enums_are_complete(self):
        self.assertTrue({"attackdouble", "attackspin", "attackheadbutt"}.issubset(ANIMATIONS))
        self.assertTrue({"Water", "Dark"}.issubset(ELEMENTS))

    def test_confirmed_cast_and_cooldown_presets(self):
        self.assertEqual(CAST_TIMES, (0.0, 0.5, 1.0, 2.0, 3.0, 4.0, 5.0))
        self.assertEqual(COOLDOWNS, (1.0, 2.0, 3.0, 4.0, 5.0, 10.0, 30.0, 60.0))

    def test_unconfirmed_cast_time_is_rejected(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "bad_time.csv"
            png_path = Path(directory) / "bad_time.png"
            export_template_csv(csv_path)
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            next(row for row in rows if row["record_type"] == "SKILL")["cast_time"] = "0.25"
            with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaises(MT2Error):
                build_card_from_csv(self.card, csv_path, png_path)

    def test_immediate_effect_with_duration_is_rejected(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "bad_duration.csv"
            png_path = Path(directory) / "bad_duration.png"
            export_template_csv(csv_path)
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            next(row for row in rows if row["record_type"] == "SKILL")["effect_1_duration"] = "3"
            with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaises(MT2Error):
                build_card_from_csv(self.card, csv_path, png_path)

    def test_extra_csv_column_reports_a_friendly_error(self):
        self.require_card()
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "extra_column.csv"
            export_template_csv(csv_path)
            lines = csv_path.read_text(encoding="utf-8-sig").splitlines()
            lines[-1] += ","
            csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
            with self.assertRaisesRegex(MT2Error, "extra column"):
                read_document_csv(csv_path)


if __name__ == "__main__":
    unittest.main()
