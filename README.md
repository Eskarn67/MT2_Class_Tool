# MMORPG Tycoon 2 Class Editor

A Windows desktop editor for the character data hidden inside MMORPG Tycoon 2 class-card PNG files. It supports 1–12 skills per card and a self-describing CSV for editing with an LLM.

The editor changes the class name, tagline, description, base health, mana, rage, movement speed, supported skill fields and ability icons. The base PNG's model, colours, scales and costume are preserved. An icon is also preserved whenever its `icon_name` field is left blank.

## Download


Windows users can download the standalone executable from the
[latest release](../../releases/latest).


No Python installation is required.


## Build the standalone Windows EXE

1. Install 64-bit Python 3 from <https://www.python.org/downloads/windows/> and enable **Add Python to PATH**.
2. Double-click `build_windows.bat`.
3. Find the standalone app at `dist\MT2ClassTool.exe`.

Python is needed only to build the EXE. The resulting executable includes Python, Pillow and Tk and can run on another Windows machine without Python installed. `run_from_source.bat` starts the editor directly for development.

## Recommended workflow

1. Export a known-good 280x500 character-class PNG from MMORPG Tycoon 2.
2. Back up your game save and that PNG.
3. Open the PNG with **Open Base PNG**. The editor loads the character and its current skills.
4. Optional: click **Load Game Icons** and select `MMORPG.zip` from the game's `Data` folder. The editor safely extracts only `abilityicons/*.png` into the user's local application-data cache.
5. Edit directly in the window, or click **Export CSV**.
6. For an LLM, use **LLM Package** to export the class CSV, icon catalogue, guide and prompt together. The package contains icon descriptions and asset paths, not copyrighted image files.
7. Import the returned class CSV and click **Validate All**.
8. Click **Build & Verify PNG**, choose a new filename, and import that new PNG in game.

Never overwrite the base card. The editor blocks that operation.

## Editor layout

- **Character:** name, card tagline, longer class description, health, mana, rage and speed.
- **Skills** shows the current count, slot, level, name, icon, definition, cast, cooldown, costs and effects. Use **Add Skill** or **Remove Last** to change the count within 1–12.
- **Selected Skill:** mechanics, costs, visuals, searchable icon picker, eight effect positions and description on one scrollable page—no three-tab modal.
- **Icon browser:** previews locally extracted game icons and searches 578 confirmed assets by category, family, filename, colour, brightness, description and tags.
- **Dark/light mode:** dark mode is the default; the top-right toggle is remembered between launches.
- **Duplicate to Next:** copies the selected ability while keeping the next slot and its unlock level.

## Self-describing CSV v2

The first column is `record_type`. Every CSV contains:

- one `SCHEMA` row describing valid values and constraints in the same columns an LLM will edit;
- one `CHARACTER` row containing name, tagline, description, health, mana, rage and speed;
- three `REFERENCE` rows explaining every effect's exact dropdown name, value meaning, duration rule and behavior;
- 1–12 `SKILL` rows, with each slot from 1 through the number of skills appearing exactly once.

The schema version is `2`. The editor can still import the earlier skills-only CSV when a base PNG is already open, so character values can be preserved safely.

The bundled CSV template starts with 12 skills. To generate a shorter template, run `python mt2_cli.py template My_Class.csv --skills 4` with your preferred count.

`character_tagline` is the short line shown below the class name. `character_description` is the larger class-role/flavor paragraph. Leaving either blank preserves the base PNG's current value; use `<blank>` to deliberately erase it. Older schema-v2 CSVs without these two columns remain importable when a base PNG is open.

Confirmed game-safe text limits are measured in UTF-8 bytes: character name 20, character tagline 80, character description 200, and each skill name 20. The tool also applies a 200-byte safety limit to each skill description. Ordinary English letters use one byte each; accented and non-Latin characters may use more. The editor rejects an overlong value before writing a PNG.

`LLM_GUIDE.md` is a standalone reference that can be supplied to an LLM alongside the CSV. The same short reusable prompt is available from **Copy LLM Prompt** in the editor.

`MT2_Icon_Catalog.csv` describes the confirmed icon paths without redistributing the artwork. **LLM Package** bundles this catalogue with the current class CSV and instructions. The catalogue's generated descriptions use category, source family, dominant colours and brightness; directly inspected icons may have more specific descriptions.

### Skill fields

- `unlock_level`: integer at least 1; normal sequence is `1, 1, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20`.
- `name`: required skill/ability name, maximum 20 UTF-8 bytes.
- `icon_name`: an exact path from `MT2_Icon_Catalog.csv`, such as `abilityicons/attack/warlock_25.png`; blank preserves the base ability icon.
- `definition`: `Attack`, `Heal`, `Buff`, `Debuff`, or `<blank>`.
- `activation_type`: confirmed value `Instant`.
- `cast_time`: confirmed presets `0`, `0.5`, `1`, `2`, `3`, `4`, or `5` seconds.
- `cooldown`: confirmed presets `1`, `2`, `3`, `4`, `5`, `10`, `30`, or `60` seconds.
- `range_type`: `Self`, `Melee`, `Missile`, or a nonnegative numeric range.
- `target_area`: `Single`, `Small Area`, `Large Area`, or a nonnegative numeric radius. The named radii are 0, 5 and 15.
- `element` (shown as **Effect type** in game): `Physical`, `Light`, `Dark`, `Fire`, `Ice`, `Water`, `Electric`, `Earth`.
- `path`: `Arc`, `Ballistic` (alias for Arc), `Straight`, `Missile`, `Skybeam`.
- `animation`: `attack`, `attackdouble`, `attackheavy`, `attackspin`, `attackheadbutt`, `cast`, `castcharge`, `castswish`, `castforce`.
- `use_weapon_animation`: `true` or `false`.
- `health_cost`, `mana_cost`, `rage_cost`: nonnegative amounts; the encoder stores them as negative effects on the user.
- `description`: maximum 200 UTF-8 bytes; blank preserves the base ability's description; `<blank>` deliberately erases it.

Each of the eight effect positions has `effect_N_type`, `effect_N_value`, and `effect_N_duration`.

Supported effects are Damage, Heal, Damage Over Time, Heal Over Time, Drain Mana, Charge Mana, Drain Mana Over Time, Charge Mana Over Time, Reduce Rage, Generate Rage, Drain Rage Over Time, Generate Rage Over Time, Siphon Health, Siphon Mana, Siphon Rage, Slow, Root In Place, Stun, Protect, Weaken and Taunt.

Durations greater than zero are required for over-time effects, Slow, Root In Place, Stun, Taunt, Protect and Weaken.

The three `REFERENCE` rows are instructions, not abilities. Each populated effect triplet contains an exact dropdown name, an explanation of the value field, and the duration requirement plus behavior. LLMs should preserve these rows unchanged and create effects only inside `SKILL` rows.

## Critical conflict rule

The game stores UI opposites using the same internal `(effect type, attribute)` and distinguishes them only by sign. Never put both members of one pair on a skill:

- Damage / Heal
- Damage Over Time / Heal Over Time
- Drain Mana / Charge Mana
- Drain Mana Over Time / Charge Mana Over Time
- Reduce Rage / Generate Rage
- Drain Rage Over Time / Generate Rage Over Time
- Protect / Weaken

The editor rejects these conflicts before touching an output PNG.

## PNG safety

The game importer can crash on malformed embedded data. This editor:

- requires a game-exported 280x500 PNG carrier;
- updates the ability count in the existing `RecordV2` structure;
- preserves the model and uses the matching base ability for each slot. Slots beyond the base card's count use its last ability as a template, including its icon and description when those fields are blank;
- recompresses the payload and updates its two-byte length header;
- rereads the finished PNG and verifies both the full record and declared compressed length before reporting success.

Values can be structurally valid but still make poor gameplay. Prefer combinations and ranges already accepted by the in-game editor, and test new cards with backups available.

## Local game-icon cache

The GitHub project and executable do not include MMORPG Tycoon 2 artwork. **Load Game Icons** asks the user for their own installed `MMORPG.zip`, validates each matching PNG and extracts only the `abilityicons` tree to `%LOCALAPPDATA%\MT2ClassTool\icons`. Archive paths, file counts, total size, individual file size, PNG validity and image dimensions are checked before use.

Common Steam install location:

```text
<Steam Library>\steamapps\common\MMORPG Tycoon 2\Data\MMORPG.zip
```

Exported character cards are normally stored here, where `<SteamID>` is the player's numeric Steam account folder:

```text
%APPDATA%\VectorStorm\MMORPG Tycoon 2\<SteamID>\prefabs\characters
```

The editor detects these locations when possible, remembers folders selected by the user, and provides a **Character Folder** button. **Blank Template** and **Copy LLM Prompt** are included inside **LLM Package**, so they are not separate toolbar actions.

The local icon cache is used only for human previews. PNG cards store an `iconName` asset path, not the icon bitmap itself. LLMs use `MT2_Icon_Catalog.csv` descriptions and tags to select the same path.

## Command line

```bat
py -3 mt2_cli.py template MT2_Class_Template.csv
py -3 mt2_cli.py export BaseCard.png class.csv
py -3 mt2_cli.py build BaseCard.png class.csv NewCard.png
py -3 mt2_cli.py validate NewCard.png
py -3 mt2_cli.py icons "C:\path\to\MMORPG.zip"
```

This is an unofficial community tool and is not affiliated with or endorsed by the developers or publishers of MMORPG Tycoon 2. MMORPG Tycoon 2 and its associated names, artwork, and assets belong to their respective owners. This repository’s licence applies only to the original source code and documentation included here.
