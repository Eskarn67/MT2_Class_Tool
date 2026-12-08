from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from mt2_core import (  # noqa: E402
    ABILITY_DESCRIPTION_MAX_BYTES, ABILITY_NAME_MAX_BYTES, ACTIVATION_TYPES, ANIMATIONS,
    AREA_VALUES, BLANK_SENTINEL, CAST_TIMES, CHARACTER_DESCRIPTION_MAX_BYTES,
    CHARACTER_NAME_MAX_BYTES, CHARACTER_TAGLINE_MAX_BYTES, COOLDOWNS, ClassDocument,
    DEFINITIONS, EFFECT_TO_INTERNAL, ELEMENTS, LEGACY_CSV_COLUMNS, MAX_EFFECTS,
    MAX_SKILLS, MIN_SKILLS, MT2Error, PATHS, RANGE_VALUES, build_card_from_document,
    export_template_csv, extract_document, new_skill, read_document_csv, validate_card,
    validate_document, write_document_csv,
)
from icon_assets import (  # noqa: E402
    create_llm_package, default_icon_cache, default_user_catalog, discover_icon_files,
    extract_ability_icons, generic_icon_metadata, load_icon_catalog,
)

DARK = {"window": "#091722", "panel": "#10283A", "input": "#081D2C", "border": "#176A9E", "accent": "#1597D4", "selected": "#167CB8", "text": "#E6F2FA", "muted": "#9FB8C8"}
LIGHT = {"window": "#EEF5F8", "panel": "#FFFFFF", "input": "#F7FBFD", "border": "#7BAFCB", "accent": "#087CB6", "selected": "#CBEAF8", "text": "#102533", "muted": "#526B78"}


def _settings_path() -> Path:
    return Path(os.environ.get("APPDATA", Path.home())) / "MT2ClassTool" / "settings.json"


def _existing_directory(value: str | Path | None) -> Path | None:
    if not value:
        return None
    path = Path(value)
    return path if path.is_dir() else None


class HoverTooltip:
    def __init__(self, widget: tk.Widget, text: str, app: "MT2ClassTool"):
        self.widget = widget
        self.text = text
        self.app = app
        self.pending: str | None = None
        self.window: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def _schedule(self, _event=None):
        self.hide()
        self.pending = self.widget.after(500, self.show)

    def show(self):
        self.pending = None
        if self.window is not None or not self.widget.winfo_ismapped():
            return
        palette = DARK if self.app.theme_name == "dark" else LIGHT
        self.window = tk.Toplevel(self.widget)
        self.window.wm_overrideredirect(True)
        self.window.attributes("-topmost", True)
        label = tk.Label(
            self.window,
            text=self.text,
            justify="left",
            wraplength=360,
            padx=8,
            pady=5,
            bg=palette["panel"],
            fg=palette["text"],
            relief="solid",
            borderwidth=1,
            font=("Segoe UI", 9),
        )
        label.pack()
        self.window.update_idletasks()
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        width = self.window.winfo_reqwidth()
        screen_width = self.widget.winfo_screenwidth()
        x = max(4, min(x, screen_width - width - 4))
        self.window.wm_geometry(f"+{x}+{y}")

    def hide(self, _event=None):
        if self.pending is not None:
            self.widget.after_cancel(self.pending)
            self.pending = None
        if self.window is not None:
            self.window.destroy()
            self.window = None


class MT2ClassTool(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MMORPG Tycoon 2 Class Editor")
        self.geometry("1440x880")
        self.minsize(1120, 720)
        self.base_png = ""
        self.skills: list[dict[str, str]] = []
        self.current_slot: int | None = None
        self.settings = self._load_settings()
        self.theme_name = self.settings.get("theme", "dark")
        self.icon_root = Path(self.settings.get("icon_directory") or default_icon_cache())
        self.icon_files = discover_icon_files(self.icon_root)
        bundled_catalog = APP_DIR / "MT2_Icon_Catalog.csv"
        custom_catalog = default_user_catalog()
        self.icon_catalog_path = custom_catalog if custom_catalog.is_file() else bundled_catalog
        try:
            self.icon_catalog = load_icon_catalog(self.icon_catalog_path)
        except MT2Error:
            self.icon_catalog_path = bundled_catalog
            try:
                self.icon_catalog = load_icon_catalog(bundled_catalog)
            except MT2Error:
                self.icon_catalog = []
        self._icon_photo = None
        self.status = tk.StringVar(value="Open a known-good MT2 class PNG, or import a schema-v2 CSV.")
        self.char_vars = {name: tk.StringVar() for name in (
            "character_name", "character_tagline", "character_description", "health", "mana", "rage", "speed"
        )}
        self.skill_vars: dict[str, tk.Variable] = {}
        self.effect_vars: list[tuple[tk.StringVar, tk.StringVar, tk.StringVar]] = []
        self.tooltips: list[HoverTooltip] = []
        self._build_ui()
        self._apply_theme()

    def _load_settings(self) -> dict[str, str]:
        try:
            value = json.loads(_settings_path().read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_settings(self):
        try:
            path = _settings_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.settings.update({"theme": self.theme_name, "icon_directory": str(self.icon_root)})
            path.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _build_ui(self):
        toolbar = ttk.Frame(self, padding=(12, 9))
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="MT2 Class Editor", style="Title.TLabel").pack(side="left", padx=(0, 18))
        buttons = (
            ("Open Base PNG", self.open_base, "Open a known-good character PNG exported by MMORPG Tycoon 2. Its model and unsupported data become the safe base for edits."),
            ("Character Folder", self.open_character_folder, "Open the game's exported character prefab folder in File Explorer."),
            ("Load Game Icons", self.load_game_icons, "Select the game's Data\\MMORPG.zip and extract only ability icons into the editor's local cache."),
            ("Import CSV", self.import_csv, "Load character and skill values from a self-describing MT2 class CSV."),
            ("Export CSV", self.export_csv, "Save the character and its current skills as an editable CSV."),
            ("LLM Package", self.export_llm_package, "Create a ZIP containing the class CSV with its schema and references, LLM instructions, prompt and searchable icon catalogue."),
            ("Build & Verify PNG", self.build_png, "Encode the current values into a new character PNG, then decode it again to verify the payload."),
        )
        for text, command, tooltip in buttons:
            button = ttk.Button(toolbar, text=text, command=command)
            button.pack(side="left", padx=3)
            self.tooltips.append(HoverTooltip(button, tooltip, self))
        self.theme_button = ttk.Button(toolbar, command=self.toggle_theme)
        self.theme_button.pack(side="right")
        self.tooltips.append(HoverTooltip(self.theme_button, "Switch between dark and light mode.", self))

        general = ttk.LabelFrame(self, text="Character", padding=10)
        general.pack(fill="x", padx=12, pady=(0, 8))
        labels = (("character_name", f"Name (max {CHARACTER_NAME_MAX_BYTES} bytes)", 26), ("health", "Health", 9), ("mana", "Mana", 9), ("rage", "Rage", 9), ("speed", "Speed", 9))
        for column, (key, label, width) in enumerate(labels):
            ttk.Label(general, text=label).grid(row=0, column=column * 2, padx=(0, 5), sticky="w")
            ttk.Entry(general, textvariable=self.char_vars[key], width=width).grid(row=0, column=column * 2 + 1, padx=(0, 16), sticky="ew")
        general.columnconfigure(1, weight=1)
        ttk.Label(general, text=f"Tagline (max {CHARACTER_TAGLINE_MAX_BYTES} bytes)").grid(row=1, column=0, sticky="w", padx=(0, 5), pady=(8, 3))
        ttk.Entry(general, textvariable=self.char_vars["character_tagline"]).grid(row=1, column=1, columnspan=9, sticky="ew", pady=(8, 3))
        ttk.Label(general, text=f"Description (max {CHARACTER_DESCRIPTION_MAX_BYTES} bytes)").grid(row=2, column=0, sticky="w", padx=(0, 5), pady=3)
        self.character_description = tk.Text(general, height=3, wrap="word", undo=True)
        self.character_description.grid(row=2, column=1, columnspan=9, sticky="ew", pady=3)
        ttk.Label(general, text=f"Blank preserves the base card. Use {BLANK_SENTINEL} to erase either text field.", style="Muted.TLabel").grid(row=3, column=0, columnspan=10, sticky="w", pady=(3, 0))
        self.base_label = ttk.Label(general, text="No base PNG loaded", style="Muted.TLabel")
        self.base_label.grid(row=4, column=0, columnspan=10, sticky="w", pady=(5, 0))

        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        left, right = ttk.Frame(panes, padding=(0, 0, 8, 0)), ttk.Frame(panes)
        panes.add(left, weight=5)
        panes.add(right, weight=7)
        skill_header = ttk.Frame(left)
        skill_header.pack(fill="x", pady=(0, 5))
        self.skill_count_label = ttk.Label(skill_header, text="Skills", style="Section.TLabel")
        self.skill_count_label.pack(side="left")
        self.remove_skill_button = ttk.Button(skill_header, text="Remove Last", command=self._remove_last_skill, state="disabled")
        self.remove_skill_button.pack(side="right")
        self.add_skill_button = ttk.Button(skill_header, text="Add Skill", command=self._add_skill, state="disabled")
        self.add_skill_button.pack(side="right", padx=5)
        columns = ("slot", "level", "name", "icon", "definition", "cast", "cooldown", "cost", "effects")
        skill_list = ttk.Frame(left)
        skill_list.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(skill_list, columns=columns, show="headings", selectmode="browse", height=16)
        headings = {"slot": "#", "level": "Lvl", "name": "Name", "icon": "Icon", "definition": "Type", "cast": "Cast", "cooldown": "CD", "cost": "Cost", "effects": "Effects"}
        widths = {"slot": 34, "level": 42, "name": 135, "icon": 110, "definition": 68, "cast": 48, "cooldown": 48, "cost": 82, "effects": 225}
        for column in columns:
            self.tree.heading(column, text=headings[column])
            self.tree.column(column, width=widths[column], minwidth=30, stretch=column in {"name", "effects"})
        skill_scroll = ttk.Scrollbar(skill_list, orient="vertical", command=self.tree.yview)
        skill_scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=skill_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._select_skill)
        nav = ttk.Frame(left)
        nav.pack(fill="x", pady=(7, 0))
        ttk.Button(nav, text="Previous", command=lambda: self._move(-1)).pack(side="left")
        ttk.Button(nav, text="Next", command=lambda: self._move(1)).pack(side="left", padx=5)
        ttk.Button(nav, text="Duplicate to Next", command=self._duplicate).pack(side="left", padx=5)
        ttk.Button(nav, text="Validate All", command=self.validate_all).pack(side="right")

        ttk.Label(right, text="Selected Skill", style="Section.TLabel").pack(anchor="w", pady=(0, 5))
        canvas = tk.Canvas(right, highlightthickness=0)
        scroll = ttk.Scrollbar(right, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self.editor = ttk.Frame(canvas, padding=(2, 0, 8, 8))
        editor_window = canvas.create_window((0, 0), window=self.editor, anchor="nw")
        self.editor.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(editor_window, width=e.width))
        self.editor_canvas = canvas
        self._build_skill_editor()

        status = ttk.Frame(self, padding=(12, 5))
        status.pack(fill="x")
        ttk.Label(status, textvariable=self.status).pack(side="left")
        self.icon_status = ttk.Label(status, text=self._icon_status_text(), style="Muted.TLabel")
        self.icon_status.pack(side="right")

    def _build_skill_editor(self):
        fields = [
            ("name", f"Skill name (max {ABILITY_NAME_MAX_BYTES} bytes)", "entry", None), ("unlock_level", "Unlock level", "entry", None),
            ("definition", "Definition", "combo", sorted(DEFINITIONS - {""}) + [BLANK_SENTINEL]), ("activation_type", "Activation", "combo", sorted(ACTIVATION_TYPES)),
            ("cast_time", "Cast time (sec)", "combo", [str(int(v)) if v.is_integer() else str(v) for v in CAST_TIMES]),
            ("cooldown", "Cooldown (sec)", "combo", [str(int(v)) if v.is_integer() else str(v) for v in COOLDOWNS]),
            ("range_type", "Range", "combo", list(RANGE_VALUES)), ("target_area", "Target area", "combo", list(AREA_VALUES)),
            ("health_cost", "Health cost", "entry", None), ("mana_cost", "Mana cost", "entry", None),
            ("rage_cost", "Rage cost", "entry", None), ("element", "Effect type", "combo", sorted(ELEMENTS)),
            ("path", "Path", "combo", sorted(PATHS)), ("animation", "Animation", "combo", sorted(ANIMATIONS)),
        ]
        mechanics = ttk.LabelFrame(self.editor, text="Mechanics, costs and visuals", padding=9)
        mechanics.pack(fill="x")
        for index, (key, label, kind, values) in enumerate(fields):
            row, pair = divmod(index, 2)
            column = pair * 2
            ttk.Label(mechanics, text=label).grid(row=row, column=column, sticky="w", padx=(0, 5), pady=3)
            variable = tk.StringVar()
            self.skill_vars[key] = variable
            widget = ttk.Combobox(mechanics, textvariable=variable, values=values, state="readonly", width=22) if kind == "combo" else ttk.Entry(mechanics, textvariable=variable, width=24)
            widget.grid(row=row, column=column + 1, sticky="ew", padx=(0, 14), pady=3)
        mechanics.columnconfigure(1, weight=1)
        mechanics.columnconfigure(3, weight=1)
        self.weapon_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(mechanics, text="Use weapon animation", variable=self.weapon_var).grid(row=(len(fields) + 1) // 2, column=0, columnspan=4, sticky="w", pady=(5, 0))

        icons = ttk.LabelFrame(self.editor, text="Ability icon", padding=9)
        icons.pack(fill="x", pady=(8, 0))
        self.skill_vars["icon_name"] = tk.StringVar()
        self.icon_preview = ttk.Label(icons, text="No preview", width=12, anchor="center")
        self.icon_preview.grid(row=0, column=0, rowspan=2, padx=(0, 10), sticky="nsew")
        ttk.Entry(icons, textvariable=self.skill_vars["icon_name"]).grid(row=0, column=1, columnspan=3, sticky="ew", pady=(0, 5))
        ttk.Button(icons, text="Choose Icon", command=self.choose_icon).grid(row=1, column=1, sticky="w")
        ttk.Button(icons, text="Preserve Base Icon", command=lambda: self.skill_vars["icon_name"].set("")).grid(row=1, column=2, sticky="w", padx=5)
        ttk.Label(icons, text="Blank preserves the icon in the base PNG.", style="Muted.TLabel").grid(row=1, column=3, sticky="e")
        icons.columnconfigure(1, weight=1)
        icons.columnconfigure(3, weight=1)
        self.skill_vars["icon_name"].trace_add("write", lambda *_args: self._refresh_icon_preview())

        effects = ttk.LabelFrame(self.editor, text="Effects on target — game conflict pairs cannot coexist", padding=9)
        effects.pack(fill="x", pady=8)
        for column, text in enumerate(("#", "Effect", "Value", "Duration (sec)")):
            ttk.Label(effects, text=text, style="Muted.TLabel").grid(row=0, column=column, sticky="w", padx=4)
        choices = [""] + list(EFFECT_TO_INTERNAL)
        for index in range(MAX_EFFECTS):
            variables = (tk.StringVar(), tk.StringVar(), tk.StringVar())
            self.effect_vars.append(variables)
            ttk.Label(effects, text=str(index + 1)).grid(row=index + 1, column=0, padx=4, pady=2)
            ttk.Combobox(effects, textvariable=variables[0], values=choices, state="readonly", width=27).grid(row=index + 1, column=1, sticky="ew", padx=4, pady=2)
            ttk.Entry(effects, textvariable=variables[1], width=12).grid(row=index + 1, column=2, sticky="ew", padx=4, pady=2)
            ttk.Entry(effects, textvariable=variables[2], width=14).grid(row=index + 1, column=3, sticky="ew", padx=4, pady=2)
        effects.columnconfigure(1, weight=1)

        flavor = ttk.LabelFrame(self.editor, text="Skill description / flavor", padding=9)
        flavor.pack(fill="both", expand=True)
        self.description = tk.Text(flavor, height=4, wrap="word", undo=True)
        self.description.pack(fill="both", expand=True)
        ttk.Label(flavor, text=f"Maximum {ABILITY_DESCRIPTION_MAX_BYTES} UTF-8 bytes. Blank preserves the base skill description; use <blank> to erase it.", style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

    def _apply_theme(self):
        p = DARK if self.theme_name == "dark" else LIGHT
        self.configure(bg=p["window"])
        style = ttk.Style(self)
        try: style.theme_use("clam")
        except tk.TclError: pass
        style.configure(".", background=p["window"], foreground=p["text"], fieldbackground=p["input"], bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"], font=("Segoe UI", 9))
        style.configure("TFrame", background=p["window"])
        style.configure("TLabelframe", background=p["panel"], bordercolor=p["border"])
        style.configure("TLabelframe.Label", background=p["panel"], foreground=p["text"], font=("Segoe UI", 10, "bold"))
        style.configure("TLabel", background=p["window"], foreground=p["text"])
        style.configure("Muted.TLabel", foreground=p["muted"])
        style.configure("Title.TLabel", font=("Segoe UI", 17, "bold"), foreground=p["accent"])
        style.configure("Section.TLabel", font=("Segoe UI", 12, "bold"), foreground=p["text"])
        style.configure("TButton", background=p["panel"], foreground=p["text"], bordercolor=p["border"], padding=(8, 5))
        style.map("TButton", background=[("active", p["accent"])], foreground=[("active", "#FFFFFF")])
        style.configure("TEntry", fieldbackground=p["input"], foreground=p["text"], insertcolor=p["text"])
        style.configure("TCombobox", fieldbackground=p["input"], foreground=p["text"], arrowcolor=p["text"])
        style.map("TCombobox", fieldbackground=[("readonly", p["input"])], foreground=[("readonly", p["text"])])
        style.configure("Treeview", background=p["input"], fieldbackground=p["input"], foreground=p["text"], rowheight=27)
        style.configure("Treeview.Heading", background=p["panel"], foreground=p["text"])
        style.map("Treeview", background=[("selected", p["selected"])], foreground=[("selected", "#FFFFFF" if self.theme_name == "dark" else p["text"])])
        self.editor_canvas.configure(bg=p["window"])
        self.description.configure(bg=p["input"], fg=p["text"], insertbackground=p["text"], relief="flat", highlightthickness=1, highlightbackground=p["border"])
        self.character_description.configure(bg=p["input"], fg=p["text"], insertbackground=p["text"], relief="flat", highlightthickness=1, highlightbackground=p["border"])
        self.theme_button.configure(text="Light mode" if self.theme_name == "dark" else "Dark mode")

    def toggle_theme(self):
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self._apply_theme(); self._save_settings()

    def _set_document(self, document: ClassDocument):
        self._flush_skill()
        self.skills = [{key: row.get(key, "") for key in LEGACY_CSV_COLUMNS} for row in document.skills]
        for key, variable in self.char_vars.items():
            if key != "character_description": variable.set(document.character.get(key, ""))
        self.character_description.delete("1.0", "end")
        self.character_description.insert("1.0", document.character.get("character_description", ""))
        self.current_slot = None
        self._refresh_tree()
        if self.skills: self.tree.selection_set("1"); self.tree.focus("1")

    def _document(self) -> ClassDocument:
        self._flush_skill()
        character = {key: variable.get().strip() for key, variable in self.char_vars.items() if key != "character_description"}
        character["character_description"] = self.character_description.get("1.0", "end-1c").strip()
        return ClassDocument(character, self.skills)

    def _refresh_tree(self):
        selected = str(self.current_slot or 1)
        count = len(self.skills)
        self.skill_count_label.configure(text=f"Skills ({count}/{MAX_SKILLS})" if count else "Skills")
        self.add_skill_button.configure(state="normal" if MIN_SKILLS <= count < MAX_SKILLS else "disabled")
        self.remove_skill_button.configure(state="normal" if count > MIN_SKILLS else "disabled")
        for item in self.tree.get_children(): self.tree.delete(item)
        for row in self.skills:
            effects = ", ".join(row.get(f"effect_{i}_type", "") for i in range(1, MAX_EFFECTS + 1) if row.get(f"effect_{i}_type", "")) or "MISSING"
            costs = [f"{label} {row.get(key, '0')}" for label, key in (("H", "health_cost"), ("M", "mana_cost"), ("R", "rage_cost")) if row.get(key, "0") not in {"", "0", "0.0"}]
            icon = Path(row.get("icon_name", "")).stem or "Preserve"
            self.tree.insert("", "end", iid=row["slot"], values=(row["slot"], row["unlock_level"], row["name"], icon, row["definition"], row["cast_time"], row["cooldown"], ", ".join(costs) or "None", effects))
        if self.tree.exists(selected): self.tree.selection_set(selected)

    def _select_skill(self, _event=None):
        selection = self.tree.selection()
        if not selection: return
        new_slot = int(selection[0])
        if self.current_slot == new_slot: return
        self._flush_skill(); self.current_slot = new_slot
        row = self.skills[new_slot - 1]
        for key, variable in self.skill_vars.items(): variable.set(row.get(key, ""))
        self.weapon_var.set(row.get("use_weapon_animation", "true").casefold() in {"true", "yes", "1"})
        for index, variables in enumerate(self.effect_vars, 1):
            variables[0].set(row.get(f"effect_{index}_type", "")); variables[1].set(row.get(f"effect_{index}_value", "")); variables[2].set(row.get(f"effect_{index}_duration", ""))
        self.description.delete("1.0", "end"); self.description.insert("1.0", row.get("description", ""))
        self._refresh_icon_preview()
        self.status.set(f"Editing skill {new_slot} of {len(self.skills)}.")

    def _flush_skill(self):
        if self.current_slot is None or not self.skills: return
        row = self.skills[self.current_slot - 1]
        for key, variable in self.skill_vars.items(): row[key] = str(variable.get()).strip()
        row["use_weapon_animation"] = "true" if self.weapon_var.get() else "false"
        for index, variables in enumerate(self.effect_vars, 1):
            row[f"effect_{index}_type"] = variables[0].get().strip(); row[f"effect_{index}_value"] = variables[1].get().strip(); row[f"effect_{index}_duration"] = variables[2].get().strip()
        row["description"] = self.description.get("1.0", "end-1c")
        if self.tree.exists(str(self.current_slot)):
            effects = ", ".join(row[f"effect_{i}_type"] for i in range(1, MAX_EFFECTS + 1) if row[f"effect_{i}_type"])
            costs = [f"{label} {row[key]}" for label, key in (("H", "health_cost"), ("M", "mana_cost"), ("R", "rage_cost")) if row[key] not in {"", "0", "0.0"}]
            icon = Path(row.get("icon_name", "")).stem or "Preserve"
            self.tree.item(str(self.current_slot), values=(row["slot"], row["unlock_level"], row["name"], icon, row["definition"], row["cast_time"], row["cooldown"], ", ".join(costs) or "None", effects or "MISSING"))

    def _move(self, delta: int):
        if not self.skills: return
        slot = max(MIN_SKILLS, min(len(self.skills), (self.current_slot or 1) + delta))
        self._focus_skill(slot)

    def _focus_skill(self, slot: int):
        item = str(slot)
        self.tree.selection_set(item)
        self.tree.focus(item)
        self.tree.see(item)
        self._select_skill()

    def _add_skill(self):
        if not MIN_SKILLS <= len(self.skills) < MAX_SKILLS:
            return
        self._flush_skill()
        slot = len(self.skills) + 1
        self.skills.append(new_skill(slot))
        self._refresh_tree()
        self._focus_skill(slot)

    def _remove_last_skill(self):
        if len(self.skills) <= MIN_SKILLS:
            return
        self._flush_skill()
        self.skills.pop()
        if self.current_slot and self.current_slot > len(self.skills):
            self.current_slot = None
            slot = len(self.skills)
        else:
            slot = self.current_slot or 1
        self._refresh_tree()
        self._focus_skill(slot)
        self.status.set(f"Editing skill {slot} of {len(self.skills)}.")

    def _duplicate(self):
        if not self.current_slot or self.current_slot >= len(self.skills): return
        self._flush_skill(); target_slot = self.current_slot + 1
        source = dict(self.skills[self.current_slot - 1]); source["slot"] = str(target_slot); source["unlock_level"] = self.skills[target_slot - 1]["unlock_level"]; source["name"] += " Copy"
        self.skills[target_slot - 1] = source; self._refresh_tree(); self._focus_skill(target_slot)

    def _icon_status_text(self) -> str:
        count = len(self.icon_files)
        return f"{count} local ability icons available." if count else "Models and icons are preserved; load MMORPG.zip to browse icons."

    def _character_directory_hint(self) -> Path | None:
        remembered = _existing_directory(self.settings.get("character_directory"))
        if remembered:
            return remembered
        root = Path(os.environ.get("APPDATA", Path.home())) / "VectorStorm" / "MMORPG Tycoon 2"
        matches = [path for path in root.glob("*/prefabs/characters") if path.is_dir()]
        if matches:
            return max(matches, key=lambda path: path.stat().st_mtime)
        return _existing_directory(root)

    def _game_data_directory_hint(self) -> Path | None:
        remembered = _existing_directory(self.settings.get("game_data_directory"))
        if remembered:
            return remembered
        candidates = []
        for variable in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(variable):
                candidates.append(Path(os.environ[variable]) / "Steam" / "steamapps" / "common" / "MMORPG Tycoon 2" / "Data")
        return next((path for path in candidates if path.is_dir()), None)

    def open_character_folder(self):
        folder = self._character_directory_hint()
        if folder is None:
            messagebox.showwarning(
                "MT2 Class Editor",
                "No character prefab folder was found yet. Export a character in-game first, then open a base PNG.",
            )
            return
        opener = getattr(os, "startfile", None)
        if opener is None:
            messagebox.showinfo("MT2 Class Editor", str(folder))
            return
        try:
            opener(str(folder))
        except OSError as exc:
            messagebox.showerror("MT2 Class Editor", f"Could not open the character folder:\n{exc}")

    def _refresh_icon_preview(self):
        if not hasattr(self, "icon_preview"):
            return
        variable = self.skill_vars.get("icon_name")
        if variable is None:
            return
        icon_name = str(variable.get()).strip()
        path = self.icon_files.get(icon_name)
        if not path or not path.is_file():
            self._icon_photo = None
            self.icon_preview.configure(image="", text="Preserve base" if not icon_name else "Preview unavailable")
            return
        try:
            with Image.open(path) as source:
                image = source.convert("RGBA")
                image.thumbnail((76, 76), Image.Resampling.LANCZOS)
                self._icon_photo = ImageTk.PhotoImage(image.copy())
            self.icon_preview.configure(image=self._icon_photo, text="")
        except OSError:
            self._icon_photo = None
            self.icon_preview.configure(image="", text="Invalid icon")

    def load_game_icons(self):
        options = dict(
            title="Select MMORPG.zip from the game's data folder",
            filetypes=[("ZIP archives", "*.zip"), ("All files", "*.*")],
        )
        initial_directory = self._game_data_directory_hint()
        if initial_directory:
            options["initialdir"] = str(initial_directory)
        path = filedialog.askopenfilename(**options)
        if not path:
            return

        def action():
            result = extract_ability_icons(path, default_icon_cache())
            self.icon_root = Path(str(result["destination"]))
            self.icon_files = discover_icon_files(self.icon_root)
            self.settings["game_data_directory"] = str(Path(path).parent)
            self._save_settings()
            self.icon_status.configure(text=self._icon_status_text())
            self._refresh_icon_preview()
            categories = result["categories"]
            details = ", ".join(f"{name.title()} {count}" for name, count in categories.items())
            return f"Extracted {result['icons']} ability icons to the local cache.\n\n{details}"

        self._run(action, "Game ability icons extracted and ready to browse.")

    def choose_icon(self):
        if not self.icon_files:
            messagebox.showwarning(
                "MT2 Class Editor",
                "No local ability icons are available. Select Load Game Icons and choose MMORPG.zip first.",
            )
            return

        records = {row["icon_name"]: dict(row) for row in self.icon_catalog if row["icon_name"] in self.icon_files}
        for icon_name in self.icon_files:
            records.setdefault(icon_name, generic_icon_metadata(icon_name))
        ordered = sorted(records.values(), key=lambda row: row["icon_name"].casefold())

        window = tk.Toplevel(self)
        window.title("Choose Ability Icon")
        window.geometry("900x650")
        window.minsize(720, 500)
        window.transient(self)
        window.grab_set()

        filters = ttk.Frame(window, padding=10)
        filters.pack(fill="x")
        ttk.Label(filters, text="Search").pack(side="left")
        search = tk.StringVar()
        ttk.Entry(filters, textvariable=search, width=38).pack(side="left", padx=(6, 14), fill="x", expand=True)
        ttk.Label(filters, text="Category").pack(side="left")
        category = tk.StringVar(value="All")
        ttk.Combobox(filters, textvariable=category, values=("All", "Attack", "Buff", "Debuff", "Heal"), state="readonly", width=12).pack(side="left", padx=(6, 0))

        body = ttk.Panedwindow(window, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        left = ttk.Frame(body)
        right = ttk.Frame(body, padding=(14, 4))
        body.add(left, weight=3)
        body.add(right, weight=2)

        scrollbar = ttk.Scrollbar(left, orient="vertical")
        p = DARK if self.theme_name == "dark" else LIGHT
        listing = tk.Listbox(
            left, yscrollcommand=scrollbar.set, exportselection=False,
            bg=p["input"], fg=p["text"], selectbackground=p["selected"],
            selectforeground="#FFFFFF", relief="flat", highlightthickness=1,
            highlightbackground=p["border"], font=("Segoe UI", 10),
        )
        scrollbar.configure(command=listing.yview)
        scrollbar.pack(side="right", fill="y")
        listing.pack(side="left", fill="both", expand=True)

        preview = ttk.Label(right, text="Select an icon", anchor="center")
        preview.pack(fill="x", pady=(10, 14))
        selected_path = tk.StringVar()
        selected_description = tk.StringVar()
        selected_tags = tk.StringVar()
        ttk.Label(right, textvariable=selected_path, wraplength=320, font=("Segoe UI", 10, "bold")).pack(anchor="w", fill="x")
        ttk.Label(right, textvariable=selected_description, wraplength=320).pack(anchor="w", fill="x", pady=(10, 0))
        ttk.Label(right, textvariable=selected_tags, wraplength=320, style="Muted.TLabel").pack(anchor="w", fill="x", pady=(10, 0))
        result_count = ttk.Label(right, style="Muted.TLabel")
        result_count.pack(anchor="w", pady=(18, 0))
        ttk.Label(right, text="The artwork remains in your local game-asset cache and is not included in LLM packages.", wraplength=320, style="Muted.TLabel").pack(anchor="w", pady=(8, 0))

        visible: list[dict[str, str]] = []
        preview_photo = {"value": None}

        def show_selection(_event=None):
            selection = listing.curselection()
            if not selection:
                return
            row = visible[selection[0]]
            selected_path.set(row["icon_name"])
            selected_description.set(row["visual_description"])
            selected_tags.set(f"Tags: {row['tags']}")
            path = self.icon_files.get(row["icon_name"])
            if path:
                try:
                    with Image.open(path) as source:
                        image = source.convert("RGBA")
                        image.thumbnail((192, 192), Image.Resampling.LANCZOS)
                        preview_photo["value"] = ImageTk.PhotoImage(image.copy())
                    preview.configure(image=preview_photo["value"], text="")
                    return
                except OSError:
                    pass
            preview_photo["value"] = None
            preview.configure(image="", text="Preview unavailable")

        def apply_selection(_event=None):
            selection = listing.curselection()
            if not selection:
                return
            self.skill_vars["icon_name"].set(visible[selection[0]]["icon_name"])
            window.destroy()

        def refresh(*_args):
            query = search.get().strip().casefold().split()
            wanted_category = category.get().casefold()
            visible.clear()
            listing.delete(0, "end")
            for row in ordered:
                if wanted_category != "all" and row["category"].casefold() != wanted_category:
                    continue
                searchable = " ".join(row.values()).casefold()
                if query and not all(term in searchable for term in query):
                    continue
                visible.append(row)
                listing.insert("end", f"{row['category']:<7}  {Path(row['icon_name']).stem}")
            result_count.configure(text=f"{len(visible)} matching icons")
            if visible:
                current = self.skill_vars["icon_name"].get()
                index = next((i for i, row in enumerate(visible) if row["icon_name"] == current), 0)
                listing.selection_set(index)
                listing.see(index)
                show_selection()
            else:
                selected_path.set("")
                selected_description.set("No icons match the current filters.")
                selected_tags.set("")
                preview_photo["value"] = None
                preview.configure(image="", text="No matches")

        listing.bind("<<ListboxSelect>>", show_selection)
        listing.bind("<Double-Button-1>", apply_selection)
        search.trace_add("write", refresh)
        category.trace_add("write", refresh)
        actions = ttk.Frame(right)
        actions.pack(side="bottom", fill="x", pady=(14, 0))
        ttk.Button(actions, text="Use This Icon", command=apply_selection).pack(side="left")
        ttk.Button(actions, text="Cancel", command=window.destroy).pack(side="right")
        refresh()

    def open_base(self):
        options = dict(title="Open a known-good MT2 class card", filetypes=[("PNG files", "*.png")])
        initial_directory = self._character_directory_hint()
        if initial_directory:
            options["initialdir"] = str(initial_directory)
        path = filedialog.askopenfilename(**options)
        if path: self._run(lambda: self._load_base(path), "Base PNG loaded and decoded.")

    def _load_base(self, path: str):
        info = validate_card(path)
        if not info["header_matches_payload"]: raise MT2Error("Base PNG has a mismatched compressed-payload header and is unsafe to use.")
        self.base_png = path
        self.settings["character_directory"] = str(Path(path).parent)
        self._save_settings()
        self.base_label.configure(text=f"Base: {path}"); self._set_document(extract_document(path)); return info

    def import_csv(self):
        path = filedialog.askopenfilename(title="Import class CSV", filetypes=[("CSV files", "*.csv")])
        if not path: return
        fallback = extract_document(self.base_png).character if self.base_png else None
        self._run(lambda: self._set_document(read_document_csv(path, fallback)), "CSV imported and validated.")

    def export_csv(self):
        if not self.skills: messagebox.showwarning("MT2 Class Editor", "Open a base PNG or import a CSV first."); return
        path = filedialog.asksaveasfilename(title="Export self-describing class CSV", defaultextension=".csv", initialfile="MT2_Class.csv", filetypes=[("CSV files", "*.csv")])
        if path: self._run(lambda: write_document_csv(path, self._document()), f"Exported self-describing CSV: {path}")

    def export_blank(self):
        path = filedialog.asksaveasfilename(title="Export blank schema-v2 template", defaultextension=".csv", initialfile="MT2_Class_Template.csv", filetypes=[("CSV files", "*.csv")])
        if path: self._run(lambda: export_template_csv(path), f"Exported blank template: {path}")

    def export_llm_package(self):
        if not self.skills:
            messagebox.showwarning("MT2 Class Editor", "Open a base PNG or import a CSV first.")
            return
        path = filedialog.asksaveasfilename(
            title="Export LLM editing package",
            defaultextension=".zip",
            initialfile="MT2_LLM_Package.zip",
            filetypes=[("ZIP archives", "*.zip")],
        )
        if not path:
            return

        def action():
            catalog_path = self.icon_catalog_path
            guide_path = APP_DIR / "LLM_GUIDE.md"
            if not catalog_path.is_file() or not guide_path.is_file():
                raise MT2Error("The bundled icon catalogue or LLM guide is missing.")
            with tempfile.TemporaryDirectory() as directory:
                class_csv = Path(directory) / "MT2_Class.csv"
                write_document_csv(class_csv, self._document())
                create_llm_package(path, class_csv, catalog_path, guide_path, self._llm_prompt())
            return "LLM package created with the class CSV, searchable icon catalogue, guide and reusable prompt."

        self._run(action, f"Exported LLM package: {path}")

    def validate_all(self):
        if not self.skills: messagebox.showwarning("MT2 Class Editor", "Nothing to validate yet."); return
        def action():
            warnings = validate_document(self._document())
            return "Valid. " + ("Warnings: " + " ".join(warnings) if warnings else "No warnings.")
        self._run(action, "All character and skill fields passed validation.")

    def build_png(self):
        if not self.base_png: messagebox.showwarning("MT2 Class Editor", "Open a known-good base PNG first. Its model and icons will be preserved."); return
        options = dict(title="Build MT2 class PNG", defaultextension=".png", initialfile=f"{self.char_vars['character_name'].get() or 'MT2_Class'}.png", filetypes=[("PNG files", "*.png")])
        initial_directory = self._character_directory_hint()
        if initial_directory:
            options["initialdir"] = str(initial_directory)
        path = filedialog.asksaveasfilename(**options)
        if not path: return
        if Path(path).resolve() == Path(self.base_png).resolve(): messagebox.showerror("MT2 Class Editor", "Choose a new filename; the base PNG will not be overwritten."); return
        self.settings["character_directory"] = str(Path(path).parent)
        self._save_settings()
        self._run(lambda: build_card_from_document(self.base_png, self._document(), path), f"Built and verified PNG: {path}")

    def _llm_prompt(self) -> str:
        return "Create or edit this MMORPG Tycoon 2 character class using only values allowed by the SCHEMA row. Fill the CHARACTER row, including character_name, character_tagline, character_description, health, mana, rage, and speed. Respect these UTF-8 byte limits: character_name 20, character_tagline 80, character_description 200, every SKILL name 20, and every SKILL description 200. Use only icon_name paths listed in MT2_Icon_Catalog.csv; choose them by category, visual_description and tags, or leave icon_name blank to preserve the base PNG icon. Read and preserve all three REFERENCE rows: they define every effect name, what its value means, its duration rule, and its behavior. Preserve the exact CSV headers, one SCHEMA row, one CHARACTER row, three REFERENCE rows and schema_version 2. Include 1-12 SKILL rows using the requested count, or keep the original count if none was requested. Use unique consecutive slot numbers starting at 1. Put effects only into SKILL effect_N_type/value/duration triplets. Never combine either member of these pairs on one skill: Damage/Heal; Damage Over Time/Heal Over Time; Drain Mana/Charge Mana; Drain Mana Over Time/Charge Mana Over Time; Reduce Rage/Generate Rage; Drain Rage Over Time/Generate Rage Over Time; Protect/Weaken. Return only the complete class CSV in a code block, with no commentary."

    def copy_llm_prompt(self):
        prompt = self._llm_prompt()
        self.clipboard_clear(); self.clipboard_append(prompt); self.status.set("LLM instructions copied. Provide the class CSV and icon catalogue to the LLM.")

    def _run(self, action, success: str):
        try: result = action()
        except MT2Error as exc: self.status.set(f"Error: {exc}"); messagebox.showerror("MT2 Class Editor", str(exc)); return
        except Exception as exc: self.status.set("Unexpected error; no PNG was accepted as complete."); messagebox.showerror("MT2 Class Editor", f"Unexpected error:\n{exc}"); return
        self.status.set(success)
        if result and isinstance(result, str): messagebox.showinfo("MT2 Class Editor", result)


if __name__ == "__main__":
    MT2ClassTool().mainloop()
