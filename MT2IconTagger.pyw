from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk

APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from icon_assets import (  # noqa: E402
    ICON_CATALOG_COLUMNS, TAG_CATEGORIES, default_icon_cache, default_user_catalog,
    discover_icon_files, load_icon_catalog, rebuild_catalog_from_icons,
    save_icon_catalog, infer_tag_category, normalise_tag_category,
)
from mt2_core import MT2Error  # noqa: E402


DARK = {"window": "#091722", "panel": "#10283A", "input": "#081D2C", "border": "#176A9E", "accent": "#1597D4", "selected": "#167CB8", "text": "#E6F2FA", "muted": "#9FB8C8"}
LIGHT = {"window": "#EEF5F8", "panel": "#FFFFFF", "input": "#F7FBFD", "border": "#7BAFCB", "accent": "#087CB6", "selected": "#CBEAF8", "text": "#102533", "muted": "#526B78"}
TAG_PATTERN = re.compile(r"[a-z0-9][a-z0-9 _-]{0,31}")


def settings_path() -> Path:
    return Path(os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or Path.home()) / "MT2ClassTool" / "settings.json"


def review_path() -> Path:
    return settings_path().with_name("icon_tagger_state.json")


class IconTagger(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MT2 Ability Icon Tagger")
        self.geometry("1320x820")
        self.minsize(980, 650)
        self.settings = self._read_json(settings_path())
        self.review_state = self._read_json(review_path())
        self.theme_name = str(self.settings.get("theme", "dark"))
        self.icon_root = Path(str(self.settings.get("icon_directory") or default_icon_cache()))
        self.icon_files = discover_icon_files(self.icon_root)
        self.catalog_path = self._initial_catalog_path()
        self.records: list[dict[str, str]] = []
        self.visible: list[dict[str, str]] = []
        self.vocabulary: list[str] = []
        self.categories = list(TAG_CATEGORIES)
        saved_category_list = self.review_state.get("categories", [])
        if isinstance(saved_category_list, list):
            for raw_category in saved_category_list:
                try:
                    category = normalise_tag_category(raw_category)
                except MT2Error:
                    continue
                if category.casefold() not in {value.casefold() for value in self.categories}:
                    self.categories.append(category)
        self.tag_categories: dict[str, str] = {}
        self.reviewed: set[str] = set(self.review_state.get("reviewed_icons", []))
        self.current_name = ""
        self.tag_vars: dict[str, tk.BooleanVar] = {}
        self.loading_tags = False
        self.dirty = False
        self.preview_photo = None

        self.search_var = tk.StringVar()
        self.category_var = tk.StringVar(value="All")
        self.unreviewed_var = tk.BooleanVar(value=False)
        self.new_tag_var = tk.StringVar()
        self.new_tag_category_var = tk.StringVar(value="Misc")
        self.status_var = tk.StringVar()
        self.path_var = tk.StringVar()
        self.details_var = tk.StringVar()
        self.description_var = tk.StringVar()

        self._build_ui()
        self._apply_theme()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Control-s>", lambda _event: self.save())
        self.bind("<Left>", lambda _event: self.move(-1))
        self.bind("<Right>", lambda _event: self.move(1))
        self._load_catalog(self.catalog_path)

    @staticmethod
    def _read_json(path: Path) -> dict:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_json(self, path: Path, value: dict):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")
        except OSError as exc:
            raise MT2Error(f"Could not save tagger settings: {exc}") from exc

    def _initial_catalog_path(self) -> Path:
        custom = default_user_catalog()
        return custom if custom.is_file() else APP_DIR / "MT2_Icon_Catalog.csv"

    def _build_ui(self):
        toolbar = ttk.Frame(self, padding=(12, 9))
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="MT2 Ability Icon Tagger", style="Title.TLabel").pack(side="left", padx=(0, 18))
        ttk.Button(toolbar, text="Open CSV", command=self.open_catalog).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Rebuild from Icon Folder", command=self.rebuild_from_icon_folder).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Save", command=self.save).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Save As", command=self.save_as).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Reset Review Progress", command=self.reset_review).pack(side="left", padx=3)
        self.theme_button = ttk.Button(toolbar, command=self.toggle_theme)
        self.theme_button.pack(side="right")

        filters = ttk.Frame(self, padding=(12, 0, 12, 8))
        filters.pack(fill="x")
        ttk.Label(filters, text="Search").pack(side="left")
        ttk.Entry(filters, textvariable=self.search_var, width=38).pack(side="left", padx=(6, 14), fill="x", expand=True)
        ttk.Label(filters, text="Category").pack(side="left")
        ttk.Combobox(filters, textvariable=self.category_var, values=("All", "Attack", "Buff", "Debuff", "Heal"), state="readonly", width=12).pack(side="left", padx=(6, 14))
        ttk.Checkbutton(filters, text="Unreviewed only", variable=self.unreviewed_var, command=self.refresh_list).pack(side="left")

        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        left = ttk.Frame(panes)
        middle = ttk.Frame(panes, padding=(14, 4))
        right = ttk.Frame(panes, padding=(8, 4))
        panes.add(left, weight=3)
        panes.add(middle, weight=4)
        panes.add(right, weight=4)

        ttk.Label(left, text="Ability Icons", style="Section.TLabel").pack(anchor="w", pady=(0, 6))
        list_frame = ttk.Frame(left)
        list_frame.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(list_frame, exportselection=False, relief="flat", highlightthickness=1, font=("Segoe UI", 10))
        list_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=list_scroll.set)
        list_scroll.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self.select_icon)

        navigation = ttk.Frame(left)
        navigation.pack(fill="x", pady=(8, 0))
        ttk.Button(navigation, text="Previous", command=lambda: self.move(-1)).pack(side="left")
        ttk.Button(navigation, text="Next", command=lambda: self.move(1)).pack(side="left", padx=5)
        ttk.Button(navigation, text="Next Unreviewed", command=self.next_unreviewed).pack(side="right")

        ttk.Label(middle, text="Preview", style="Section.TLabel").pack(anchor="w", pady=(0, 6))
        self.preview = ttk.Label(middle, text="Icon preview unavailable", anchor="center")
        self.preview.pack(fill="both", expand=True)
        ttk.Label(middle, textvariable=self.path_var, wraplength=440, font=("Segoe UI", 10, "bold")).pack(anchor="w", fill="x", pady=(10, 0))
        ttk.Label(middle, textvariable=self.details_var, wraplength=440, style="Muted.TLabel").pack(anchor="w", fill="x", pady=(5, 0))
        ttk.Label(middle, textvariable=self.description_var, wraplength=440).pack(anchor="w", fill="x", pady=(8, 0))
        ttk.Button(middle, text="Mark Reviewed && Next", command=self.mark_reviewed_and_next).pack(anchor="e", pady=(14, 0))

        ttk.Label(right, text="Tags for Selected Icon", style="Section.TLabel").pack(anchor="w", pady=(0, 6))
        category_actions = ttk.Frame(right)
        category_actions.pack(fill="x", pady=(0, 6))
        ttk.Label(category_actions, text="Category").pack(side="left")
        self.tag_category_combo = ttk.Combobox(category_actions, textvariable=self.new_tag_category_var, values=tuple(self.categories), state="readonly", width=14)
        self.tag_category_combo.pack(side="left", padx=(6, 5))
        ttk.Button(category_actions, text="Add Category", command=self.add_category).pack(side="left")

        tag_actions = ttk.Frame(right)
        tag_actions.pack(fill="x", pady=(0, 8))
        ttk.Entry(tag_actions, textvariable=self.new_tag_var).pack(side="left", fill="x", expand=True)
        ttk.Button(tag_actions, text="Add / Move Tag", command=self.add_tag).pack(side="left", padx=(5, 0))
        ttk.Button(tag_actions, text="Remove Tag", command=self.remove_tag).pack(side="left", padx=(5, 0))
        ttk.Label(right, text="Choose a category when creating a tag. Enter an existing tag to move it, or add your own reusable category. Categories organise the checkboxes without changing the CSV schema.", wraplength=390, style="Muted.TLabel").pack(anchor="w", fill="x", pady=(0, 8))

        tag_frame = ttk.Frame(right)
        tag_frame.pack(fill="both", expand=True)
        self.tag_canvas = tk.Canvas(tag_frame, highlightthickness=0)
        tag_scroll = ttk.Scrollbar(tag_frame, orient="vertical", command=self.tag_canvas.yview)
        self.tag_canvas.configure(yscrollcommand=tag_scroll.set)
        tag_scroll.pack(side="right", fill="y")
        self.tag_canvas.pack(side="left", fill="both", expand=True)
        self.tag_inner = ttk.Frame(self.tag_canvas)
        self.tag_window = self.tag_canvas.create_window((0, 0), window=self.tag_inner, anchor="nw")
        self.tag_inner.bind("<Configure>", lambda _event: self.tag_canvas.configure(scrollregion=self.tag_canvas.bbox("all")))
        self.tag_canvas.bind("<Configure>", lambda event: self.tag_canvas.itemconfigure(self.tag_window, width=event.width))

        status = ttk.Frame(self, padding=(12, 5))
        status.pack(fill="x")
        ttk.Label(status, textvariable=self.status_var).pack(side="left")
        self.catalog_label = ttk.Label(status, style="Muted.TLabel")
        self.catalog_label.pack(side="right")

        self.search_var.trace_add("write", lambda *_args: self.refresh_list())
        self.category_var.trace_add("write", lambda *_args: self.refresh_list())

    def _apply_theme(self):
        palette = DARK if self.theme_name == "dark" else LIGHT
        self.configure(bg=palette["window"])
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", background=palette["panel"], foreground=palette["text"], fieldbackground=palette["input"])
        style.configure("TFrame", background=palette["window"])
        style.configure("TLabel", background=palette["window"], foreground=palette["text"])
        style.configure("Muted.TLabel", foreground=palette["muted"])
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"), foreground=palette["accent"])
        style.configure("Section.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("TButton", background=palette["panel"], foreground=palette["text"], bordercolor=palette["border"], padding=(8, 5))
        style.map("TButton", background=[("active", palette["selected"]), ("pressed", palette["accent"])])
        style.configure("TCheckbutton", background=palette["window"], foreground=palette["text"])
        style.map("TCheckbutton", background=[("active", palette["window"])])
        style.configure("TEntry", fieldbackground=palette["input"], foreground=palette["text"], bordercolor=palette["border"])
        style.configure("TCombobox", fieldbackground=palette["input"], foreground=palette["text"], bordercolor=palette["border"])
        self.listbox.configure(bg=palette["input"], fg=palette["text"], selectbackground=palette["selected"], selectforeground="#FFFFFF", highlightbackground=palette["border"])
        self.tag_canvas.configure(bg=palette["window"])
        self.theme_button.configure(text="Light Mode" if self.theme_name == "dark" else "Dark Mode")

    def toggle_theme(self):
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self.settings["theme"] = self.theme_name
        try:
            self._write_json(settings_path(), self.settings)
        except MT2Error:
            pass
        self._apply_theme()

    def _load_catalog(self, path: Path):
        try:
            records = load_icon_catalog(path)
        except MT2Error as exc:
            messagebox.showerror("MT2 Icon Tagger", str(exc))
            return
        self.catalog_path = path
        self.records = records
        found_tags = {
            tag.strip().casefold()
            for row in records
            for tag in row.get("tags", "").split(",")
            if tag.strip()
        }
        saved_tags = {str(tag).strip().casefold() for tag in self.review_state.get("custom_tags", []) if str(tag).strip()}
        self.vocabulary = sorted(found_tags | saved_tags)
        saved_categories = self.review_state.get("tag_categories", {})
        if not isinstance(saved_categories, dict):
            saved_categories = {}
        for raw_category in saved_categories.values():
            try:
                category = normalise_tag_category(raw_category)
            except MT2Error:
                continue
            if category.casefold() not in {value.casefold() for value in self.categories}:
                self.categories.append(category)
        self.tag_category_combo.configure(values=tuple(self.categories))
        self.tag_categories = {
            tag: saved_categories.get(tag) if saved_categories.get(tag) in self.categories else infer_tag_category(tag)
            for tag in self.vocabulary
        }
        known_names = {row["icon_name"] for row in records}
        self.reviewed.intersection_update(known_names)
        self.current_name = str(self.review_state.get("last_icon", ""))
        self.dirty = False
        self._rebuild_tag_checkboxes()
        self.refresh_list()
        self.catalog_label.configure(text=f"Catalogue: {path}")

    def open_catalog(self):
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(title="Open MT2 icon catalogue", filetypes=[("CSV files", "*.csv")])
        if path:
            self._load_catalog(Path(path))

    def rebuild_from_icon_folder(self):
        self.icon_files = discover_icon_files(self.icon_root)
        try:
            rows, summary = rebuild_catalog_from_icons(self.icon_root, self.records)
        except MT2Error as exc:
            messagebox.showerror("MT2 Icon Tagger", str(exc))
            return
        missing = list(summary["missing"])
        if missing:
            preview = "\n".join(missing[:8])
            if len(missing) > 8:
                preview += f"\n...and {len(missing) - 8} more"
            if not messagebox.askyesno(
                "MT2 Icon Tagger",
                f"The icon folder contains {summary['found']} PNGs, but {len(missing)} existing catalogue rows no longer have a file:\n\n{preview}\n\nRemove those missing rows and continue?",
            ):
                return
        current = self.current_name
        self.records = rows
        known_names = {row["icon_name"] for row in rows}
        self.reviewed.intersection_update(known_names)
        found_tags = {
            tag.strip().casefold()
            for row in rows
            for tag in row.get("tags", "").split(",")
            if tag.strip()
        }
        self.vocabulary = sorted(set(self.vocabulary) | found_tags)
        for tag in self.vocabulary:
            self.tag_categories.setdefault(tag, infer_tag_category(tag))
        self.current_name = current if current in known_names else (rows[0]["icon_name"] if rows else "")
        self._rebuild_tag_checkboxes()
        self.dirty = True
        self.refresh_list()
        added = list(summary["added"])
        added_text = "\n".join(added[:10]) if added else "(none)"
        if len(added) > 10:
            added_text += f"\n...and {len(added) - 10} more"
        messagebox.showinfo(
            "MT2 Icon Tagger",
            f"Rebuilt the catalogue from {summary['found']} icon PNGs.\n\n"
            f"Preserved existing rows: {summary['preserved']}\n"
            f"Generated new rows: {len(added)}\n"
            f"Removed missing rows: {len(missing)}\n\n"
            f"New icons:\n{added_text}\n\nClick Save when you are ready to write the CSV.",
        )

    def _normalise_new_tag(self) -> str:
        tag = " ".join(self.new_tag_var.get().strip().casefold().split())
        if not TAG_PATTERN.fullmatch(tag):
            raise MT2Error("Tags must be 1-32 characters and use only letters, numbers, spaces, hyphens or underscores.")
        return tag

    def add_category(self):
        value = simpledialog.askstring(
            "Add Tag Category",
            "Category name (for example Element, Creature or Theme):",
            parent=self,
        )
        if value is None:
            return
        try:
            category = normalise_tag_category(value)
        except MT2Error as exc:
            messagebox.showerror("MT2 Icon Tagger", str(exc))
            return
        existing = next((name for name in self.categories if name.casefold() == category.casefold()), None)
        if existing:
            self.new_tag_category_var.set(existing)
            messagebox.showinfo("MT2 Icon Tagger", f"The category '{existing}' already exists.")
            return
        self.categories.append(category)
        self.tag_category_combo.configure(values=tuple(self.categories))
        self.new_tag_category_var.set(category)
        self._rebuild_tag_checkboxes()
        self._show_current()
        self.dirty = True

    def add_tag(self):
        try:
            tag = self._normalise_new_tag()
        except MT2Error as exc:
            messagebox.showerror("MT2 Icon Tagger", str(exc))
            return
        category = self.new_tag_category_var.get()
        if category not in self.categories:
            category = "Misc"
        is_new = tag not in self.vocabulary
        category_changed = self.tag_categories.get(tag) != category
        if is_new:
            self.vocabulary.append(tag)
            self.vocabulary.sort()
        self.tag_categories[tag] = category
        if is_new or category_changed:
            self._rebuild_tag_checkboxes()
            self._show_current()
            self.dirty = True
        self.new_tag_var.set("")
        variable = self.tag_vars.get(tag)
        if variable and self.current_name:
            variable.set(True)
            self._tags_changed()

    def remove_tag(self):
        try:
            tag = self._normalise_new_tag()
        except MT2Error as exc:
            messagebox.showerror("MT2 Icon Tagger", str(exc))
            return
        if tag not in self.vocabulary:
            messagebox.showinfo("MT2 Icon Tagger", f"The tag '{tag}' does not exist.")
            return
        if not messagebox.askyesno("MT2 Icon Tagger", f"Remove '{tag}' from the tag list and every icon?"):
            return
        for row in self.records:
            tags = [value for value in row["tags"].split(",") if value and value != tag]
            row["tags"] = ",".join(tags)
        self.vocabulary.remove(tag)
        self.tag_categories.pop(tag, None)
        self.new_tag_var.set("")
        self._rebuild_tag_checkboxes()
        self._show_current()
        self.dirty = True
        self.refresh_list(preserve_current=True)

    def _rebuild_tag_checkboxes(self):
        for child in self.tag_inner.winfo_children():
            child.destroy()
        self.tag_vars.clear()
        for section_index, category in enumerate(self.categories):
            section = ttk.LabelFrame(self.tag_inner, text=category, padding=7)
            section.grid(row=section_index, column=0, sticky="ew", pady=(0, 8))
            tags = [tag for tag in self.vocabulary if self.tag_categories.get(tag, "Misc") == category]
            if not tags:
                ttk.Label(section, text="No tags in this category", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
            for index, tag in enumerate(tags):
                variable = tk.BooleanVar()
                self.tag_vars[tag] = variable
                ttk.Checkbutton(section, text=tag, variable=variable, command=self._tags_changed).grid(
                    row=index // 3, column=index % 3, sticky="w", padx=(0, 14), pady=3
                )
            for column in range(3):
                section.columnconfigure(column, weight=1)
        self.tag_inner.columnconfigure(0, weight=1)

    def _current_record(self) -> dict[str, str] | None:
        return next((row for row in self.records if row["icon_name"] == self.current_name), None)

    def _tags_changed(self):
        if self.loading_tags:
            return
        row = self._current_record()
        if row is None:
            return
        row["tags"] = ",".join(tag for tag in self.vocabulary if self.tag_vars[tag].get())
        self.dirty = True
        self._update_status()

    def refresh_list(self, preserve_current: bool = True):
        if not self.records:
            return
        current = self.current_name if preserve_current else ""
        terms = self.search_var.get().strip().casefold().split()
        category = self.category_var.get().casefold()
        self.visible = []
        for row in self.records:
            if category != "all" and row["category"].casefold() != category:
                continue
            if self.unreviewed_var.get() and row["icon_name"] in self.reviewed:
                continue
            searchable = " ".join(row.get(column, "") for column in ICON_CATALOG_COLUMNS).casefold()
            if terms and not all(term in searchable for term in terms):
                continue
            self.visible.append(row)
        self.listbox.delete(0, "end")
        for row in self.visible:
            marker = "✓" if row["icon_name"] in self.reviewed else " "
            self.listbox.insert("end", f"{marker}  {row['category']:<7} {Path(row['icon_name']).stem}")
        if self.visible:
            index = next((i for i, row in enumerate(self.visible) if row["icon_name"] == current), 0)
            self.listbox.selection_set(index)
            self.listbox.see(index)
            self.current_name = self.visible[index]["icon_name"]
            self._show_current()
        else:
            self.current_name = ""
            self._clear_current("No icons match the current filters.")
        self._update_status()

    def select_icon(self, _event=None):
        selection = self.listbox.curselection()
        if not selection or selection[0] >= len(self.visible):
            return
        self.current_name = self.visible[selection[0]]["icon_name"]
        self._show_current()

    def _show_current(self):
        row = self._current_record()
        if row is None:
            self._clear_current("Select an icon.")
            return
        self.path_var.set(row["icon_name"])
        self.details_var.set(f"{row['category']} • {row['family']} • {row['primary_color']} / {row['secondary_color']} • {row['brightness']}")
        self.description_var.set(row["visual_description"])
        selected_tags = {tag for tag in row["tags"].split(",") if tag}
        self.loading_tags = True
        for tag, variable in self.tag_vars.items():
            variable.set(tag in selected_tags)
        self.loading_tags = False
        path = self.icon_files.get(row["icon_name"])
        if path and path.is_file():
            try:
                with Image.open(path) as source:
                    image = source.convert("RGBA")
                    image = image.resize((320, 320), Image.Resampling.NEAREST)
                    self.preview_photo = ImageTk.PhotoImage(image)
                self.preview.configure(image=self.preview_photo, text="")
            except OSError:
                self._clear_preview("Invalid icon image")
        else:
            self._clear_preview("Icon not found in the AppData cache.\nUse Load Game Icons in the main editor first.")
        self.review_state["last_icon"] = self.current_name
        self._update_status()

    def _clear_preview(self, text: str):
        self.preview_photo = None
        self.preview.configure(image="", text=text)

    def _clear_current(self, text: str):
        self.path_var.set("")
        self.details_var.set("")
        self.description_var.set(text)
        self._clear_preview(text)
        self.loading_tags = True
        for variable in self.tag_vars.values():
            variable.set(False)
        self.loading_tags = False

    def move(self, offset: int):
        if not self.visible:
            return
        index = next((i for i, row in enumerate(self.visible) if row["icon_name"] == self.current_name), 0)
        index = max(0, min(len(self.visible) - 1, index + offset))
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index)
        self.listbox.see(index)
        self.current_name = self.visible[index]["icon_name"]
        self._show_current()

    def mark_reviewed_and_next(self):
        if not self.current_name:
            return
        self.reviewed.add(self.current_name)
        self.dirty = True
        self.next_unreviewed()

    def next_unreviewed(self):
        if not self.records:
            return
        start = next((i for i, row in enumerate(self.records) if row["icon_name"] == self.current_name), -1)
        for step in range(1, len(self.records) + 1):
            row = self.records[(start + step) % len(self.records)]
            if row["icon_name"] not in self.reviewed:
                self.search_var.set("")
                self.category_var.set("All")
                self.unreviewed_var.set(False)
                self.refresh_list()
                index = next(i for i, visible_row in enumerate(self.visible) if visible_row["icon_name"] == row["icon_name"])
                self.listbox.selection_clear(0, "end")
                self.listbox.selection_set(index)
                self.listbox.see(index)
                self.current_name = row["icon_name"]
                self._show_current()
                return
        messagebox.showinfo("MT2 Icon Tagger", "Every icon in this catalogue has been reviewed.")

    def reset_review(self):
        if not self.reviewed:
            return
        if messagebox.askyesno("MT2 Icon Tagger", "Clear the reviewed status for every icon? Tags will not be removed."):
            self.reviewed.clear()
            self.dirty = True
            self.refresh_list()

    def _state_document(self) -> dict:
        return {
            "catalog_path": str(self.catalog_path),
            "categories": self.categories,
            "custom_tags": self.vocabulary,
            "tag_categories": {tag: self.tag_categories.get(tag, "Misc") for tag in self.vocabulary},
            "last_icon": self.current_name,
            "reviewed_icons": sorted(self.reviewed),
        }

    def _save_to(self, path: Path):
        save_icon_catalog(path, self.records)
        self.catalog_path = path
        self._write_json(review_path(), self._state_document())
        self.review_state = self._state_document()
        self.dirty = False
        self.catalog_label.configure(text=f"Catalogue: {path}")
        self._update_status()

    def save(self):
        target = self.catalog_path
        if target.resolve() == (APP_DIR / "MT2_Icon_Catalog.csv").resolve():
            target = default_user_catalog()
        try:
            self._save_to(target)
        except MT2Error as exc:
            messagebox.showerror("MT2 Icon Tagger", str(exc))
            return
        messagebox.showinfo("MT2 Icon Tagger", f"Saved {len(self.records)} icons to:\n{target}\n\nThe main Class Editor will use this custom catalogue automatically.")

    def save_as(self):
        path = filedialog.asksaveasfilename(
            title="Save MT2 icon catalogue",
            defaultextension=".csv",
            initialfile="MT2_Icon_Catalog.csv",
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        try:
            self._save_to(Path(path))
        except MT2Error as exc:
            messagebox.showerror("MT2 Icon Tagger", str(exc))
            return
        messagebox.showinfo("MT2 Icon Tagger", f"Saved {len(self.records)} icons to:\n{path}")

    def _update_status(self):
        reviewed = len(self.reviewed & {row["icon_name"] for row in self.records})
        suffix = " • Unsaved changes" if self.dirty else ""
        self.status_var.set(f"{len(self.visible)} shown • {reviewed}/{len(self.records)} reviewed • {len(self.vocabulary)} tags{suffix}")

    def _confirm_discard(self) -> bool:
        return not self.dirty or messagebox.askyesno("MT2 Icon Tagger", "Discard unsaved tag and review changes?")

    def close(self):
        if not self._confirm_discard():
            return
        self.destroy()


if __name__ == "__main__":
    IconTagger().mainloop()
