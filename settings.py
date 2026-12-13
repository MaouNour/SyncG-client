#!/usr/bin/env python
"""Settings editor for the syncG client.

    python settings.py          GUI (falls back to the text menu if tkinter is missing)
    python settings.py --cli    text menu for the sources (use library.py for the library)

A *source* is {"path", "method", "type", "suffixes"}, so every path can use its own
method and a method can have several paths. Sources are saved in the client's sqlite
`config` table (key: sources). With no sources saved the client falls back to
SYNCG_PATHES / SYNCG_REG (and then ~/sync) as "folders" of type "games".

The GUI also has a Library tab (and an Ignored tab) that talk to library.py.
"""
import json
import os
import re
import sys

import client  # the client script, must be in the same folder
import library  # manages the games / media stored locally

SUFFIX_METHODS = ("suffix", "redwn")


# ---------- sources ----------


def get_sources(conn) -> list[dict]:
    return json.loads(client.get_config(conn, "sources") or "[]")


def set_sources(conn, sources: list[dict]):
    client.set_config(conn, "sources", json.dumps(sources))


def prepare_source(src: dict) -> tuple[dict, str | None]:
    """Validate / normalise a source. Returns (source, warning); raises ValueError."""
    path = (src.get("path") or "").strip()
    method = (src.get("method") or "folders").strip().lower()
    type_ = (src.get("type") or "").strip().lower()
    suffixes = [s.strip().lower() for s in src.get("suffixes") or [] if s.strip()]
    suffixes = [s if s.startswith((".", "*")) else "." + s for s in suffixes]

    if not path:
        raise ValueError("path / regex is empty")
    if method not in client.METHODS:
        raise ValueError(f"unknown method '{method}' (use {', '.join(client.METHODS)})")
    if not type_:
        raise ValueError("type is empty")
    if method == "suffix" and not suffixes:
        raise ValueError("the suffix method needs at least one suffix")

    if method == "regex":
        try:
            re.compile(path)
        except re.error as e:
            raise ValueError(f"invalid regex: {e}") from e
        prefix = client.regex_prefix(path)
        warn = (
            None
            if os.path.isdir(prefix)
            else f"the search starts in '{prefix}', which is not a folder, "
            "so this pattern will find nothing"
        )
    else:
        path = os.path.abspath(os.path.expanduser(path))
        warn = None if os.path.isdir(path) else "that folder doesn't exist (yet)"
    if method not in SUFFIX_METHODS:
        suffixes = []
    return {"path": path, "method": method, "type": type_, "suffixes": suffixes}, warn


def describe(src: dict) -> str:
    text = f"{src['path']}  [{src['method']} -> {src['type']}]"
    if src.get("suffixes"):
        text += "  " + ", ".join(src["suffixes"])
    return text


def source_from_preset(name: str) -> dict:
    preset = client.PRESETS[name]
    return {
        "path": "",
        "method": preset["method"],
        "type": name,
        "suffixes": list(preset["suffixes"]),
    }


# ---------- CLI ----------

MENU = """
 1) Add source     2) Edit source     3) Remove source
 4) Preview what the client would find
 0) Quit
"""


def ask(label: str, default: str = "") -> str:
    shown = f" [{default}]" if default else ""
    return input(f"{label}{shown}: ").strip() or default


def ask_source(src: dict | None = None) -> dict:
    if src is None:
        preset = ask(f"Preset ({', '.join(client.PRESETS)}; blank = custom)").lower()
        src = (
            source_from_preset(preset)
            if preset in client.PRESETS
            else {"path": "", "method": "folders", "type": "games", "suffixes": []}
        )
    out = dict(src)
    out["path"] = ask("Path (the regex itself for the regex method)", src["path"])
    out["method"] = ask(f"Method ({'/'.join(client.METHODS)})", src["method"])
    out["type"] = ask("Type", src["type"])
    if out["method"].lower() in SUFFIX_METHODS:
        raw = ask("Suffixes, comma separated", ", ".join(src.get("suffixes", [])))
        out["suffixes"] = raw.split(",")
    return out


def pick(items: list[str], what: str) -> int | None:
    if not items:
        print(f"No {what}s yet.")
        return None
    for i, item in enumerate(items, 1):
        print(f"  {i}) {item}")
    choice = input(f"{what} number (blank to cancel): ").strip()
    if choice.isdigit() and 1 <= int(choice) <= len(items):
        return int(choice) - 1
    return None


def cli(conn):
    try:
        while True:
            sources = get_sources(conn)
            print("\n== syncG settings ==")
            if sources:
                for i, s in enumerate(sources, 1):
                    print(f" {i}) {describe(s)}")
            else:
                print(" (no sources saved: using SYNCG_PATHES / ~/sync as folders)")
            print(MENU)

            choice = input("> ").strip()
            if choice == "0":
                return
            warn = None
            try:
                if choice == "1":
                    src, warn = prepare_source(ask_source())
                    sources.append(src)
                    set_sources(conn, sources)
                elif choice in ("2", "3"):
                    i = pick([describe(s) for s in sources], "source")
                    if i is None:
                        continue
                    if choice == "2":
                        sources[i], warn = prepare_source(ask_source(sources[i]))
                    else:
                        del sources[i]
                    set_sources(conn, sources)
                elif choice == "4":
                    found = client.find_games(conn)
                    print(f"{len(found)} item(s) found")
                    for path, type_ in found:
                        print(f"  [{type_}] {path}")
            except ValueError as e:
                print("Error:", e)
            if warn:
                print("Warning:", warn)
    except (EOFError, KeyboardInterrupt):
        print()


# ---------- GUI ----------


def gui(conn):
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk

    root = tk.Tk()
    root.title("syncG settings")
    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=6, pady=6)

    def add_buttons(parent, buttons):
        bar = ttk.Frame(parent)
        for text, fn in buttons:
            ttk.Button(bar, text=text, command=fn).pack(side="left", padx=2)
        return bar

    # ----- Sources tab -----

    class SourceDialog(simpledialog.Dialog):
        def __init__(self, parent, src):
            self.src = src
            self.value = self.warn = None
            super().__init__(parent, "Source")

        def body(self, master):
            s = self.src
            self.v = {
                "path": tk.StringVar(value=s.get("path", "")),
                "method": tk.StringVar(value=s.get("method", "folders")),
                "type": tk.StringVar(value=s.get("type", "games")),
                "suffixes": tk.StringVar(value=", ".join(s.get("suffixes", []))),
            }
            preset = tk.StringVar()
            ttk.Label(master, text="Preset").grid(row=0, column=0, sticky="w")
            pbox = ttk.Combobox(
                master, textvariable=preset, values=list(client.PRESETS), state="readonly"
            )
            pbox.grid(row=0, column=1, sticky="ew", pady=2)
            pbox.bind("<<ComboboxSelected>>", lambda _e: self.use_preset(preset.get()))
            ttk.Label(master, text="Path / regex").grid(row=1, column=0, sticky="w")
            entry = ttk.Entry(master, textvariable=self.v["path"], width=50)
            entry.grid(row=1, column=1, pady=2)
            ttk.Button(master, text="Browse", command=self.browse).grid(row=1, column=2)
            ttk.Label(master, text="Method").grid(row=2, column=0, sticky="w")
            ttk.Combobox(
                master,
                textvariable=self.v["method"],
                values=list(client.METHODS),
                state="readonly",
            ).grid(row=2, column=1, sticky="ew", pady=2)
            ttk.Label(master, text="Type").grid(row=3, column=0, sticky="w")
            ttk.Entry(master, textvariable=self.v["type"]).grid(
                row=3, column=1, sticky="ew", pady=2
            )
            ttk.Label(master, text="Suffixes").grid(row=4, column=0, sticky="w")
            ttk.Entry(master, textvariable=self.v["suffixes"]).grid(
                row=4, column=1, sticky="ew", pady=2
            )
            ttk.Label(
                master,
                text="comma separated, e.g. .mp3, .flac, .tar.*  (suffix / redwn methods)",
            ).grid(row=5, column=1, sticky="w")
            return entry

        def use_preset(self, name):
            preset = client.PRESETS[name]
            self.v["method"].set(preset["method"])
            self.v["type"].set(name)
            self.v["suffixes"].set(", ".join(preset["suffixes"]))

        def browse(self):
            folder = filedialog.askdirectory(parent=self)
            if folder:
                self.v["path"].set(folder)

        def validate(self):
            raw = {k: v.get() for k, v in self.v.items()}
            raw["suffixes"] = raw["suffixes"].split(",")
            try:
                self.value, self.warn = prepare_source(raw)
            except ValueError as e:
                messagebox.showerror("Invalid", str(e), parent=self)
                return False
            return True

        def apply(self):
            self.result = self.value

    sources_tab = ttk.Frame(notebook, padding=6)
    notebook.add(sources_tab, text="Sources")
    ttk.Label(
        sources_tab,
        text="Each source has its own method. Rows are grouped by method.",
    ).pack(anchor="w")
    cols = ("path", "method", "type", "suffixes")
    src_tree = ttk.Treeview(sources_tab, columns=cols, show="headings", height=10)
    for col, width in zip(cols, (340, 70, 70, 300)):
        src_tree.heading(col, text=col.capitalize())
        src_tree.column(col, width=width)
    src_tree.pack(fill="both", expand=True, pady=4)
    empty_hint = ttk.Label(sources_tab, foreground="gray")
    empty_hint.pack(anchor="w")

    def refresh_sources():
        src_tree.delete(*src_tree.get_children())
        sources = get_sources(conn)
        order = sorted(
            range(len(sources)),
            key=lambda i: (sources[i]["method"], sources[i]["type"], sources[i]["path"]),
        )
        for i in order:
            s = sources[i]
            src_tree.insert(
                "",
                "end",
                iid=str(i),
                values=(s["path"], s["method"], s["type"], ", ".join(s.get("suffixes", []))),
            )
        empty_hint.config(
            text="" if sources else "No sources saved: the client uses SYNCG_PATHS / ~/sync as folders."
        )

    def edit_source(index=None):
        sources = get_sources(conn)
        start = sources[index] if index is not None else {}
        dialog = SourceDialog(root, start)
        if dialog.result is None:
            return
        if index is None:
            sources.append(dialog.result)
        else:
            sources[index] = dialog.result
        set_sources(conn, sources)
        if dialog.warn:
            messagebox.showwarning("Heads up", dialog.warn)
        refresh_sources()

    def selected_source():
        sel = src_tree.selection()
        return int(sel[0]) if sel else None

    def edit_selected():
        index = selected_source()
        if index is not None:
            edit_source(index)

    def remove_source():
        index = selected_source()
        if index is None:
            return
        sources = get_sources(conn)
        del sources[index]
        set_sources(conn, sources)
        refresh_sources()

    def preview():
        found = client.find_games(conn)
        win = tk.Toplevel(root)
        win.title(f"{len(found)} item(s) found")
        text = tk.Text(win, width=100, height=24)
        text.pack(fill="both", expand=True)
        text.insert("end", "\n".join(f"[{t}] {p}" for p, t in found) or "Nothing found")
        text.config(state="disabled")

    add_buttons(
        sources_tab,
        [
            ("Add", edit_source),
            ("Edit", edit_selected),
            ("Remove", remove_source),
            ("Preview what the client would find", preview),
        ],
    ).pack(anchor="w")
    src_tree.bind("<Double-1>", lambda _e: edit_selected())

    # ----- Library tab -----

    lib_tab = ttk.Frame(notebook, padding=6)
    notebook.add(lib_tab, text="Library")
    type_filter = tk.StringVar(value="all")
    search = tk.StringVar()
    bar = ttk.Frame(lib_tab)
    bar.pack(fill="x")
    ttk.Label(bar, text="Type:").pack(side="left")
    type_box = ttk.Combobox(bar, textvariable=type_filter, state="readonly", width=12)
    type_box.pack(side="left", padx=4)
    ttk.Label(bar, text="Search:").pack(side="left", padx=(8, 0))
    ttk.Entry(bar, textvariable=search, width=24).pack(side="left", padx=4)
    count = ttk.Label(bar)
    count.pack(side="right")

    lib_cols = ("name", "type", "path", "modified")
    lib_tree = ttk.Treeview(
        lib_tab, columns=lib_cols, show="headings", selectmode="extended", height=14
    )
    for col, width in zip(lib_cols, (200, 70, 380, 150)):
        lib_tree.heading(col, text=col.capitalize())
        lib_tree.column(col, width=width)
    lib_tree.pack(fill="both", expand=True, pady=4)

    def refresh_library(*_args):
        type_box["values"] = ["all"] + library.types(conn)
        lib_tree.delete(*lib_tree.get_children())
        wanted = None if type_filter.get() == "all" else type_filter.get()
        rows = library.list_entries(conn, wanted, search.get())
        for r in rows:
            lib_tree.insert(
                "",
                "end",
                iid=str(r["id"]),
                values=(r["name"], r["type"], r["path"], r["last_modified"]),
            )
        count.config(text=f"{len(rows)} item(s)")

    def selected_ids() -> list[int]:
        return [int(i) for i in lib_tree.selection()]

    def guarded(fn, *args):
        try:
            fn(conn, *args)
        except ValueError as e:
            messagebox.showerror("Invalid", str(e))
        refresh_library()
        refresh_ignored()

    def lib_add():
        path = simpledialog.askstring("Add", "Path (file or folder):", parent=root)
        if not path:
            return
        default = type_filter.get() if type_filter.get() != "all" else "games"
        type_ = simpledialog.askstring("Add", "Type:", initialvalue=default, parent=root)
        if type_:
            guarded(library.add_entry, path, type_)

    def lib_rename():
        ids = selected_ids()
        if len(ids) != 1:
            messagebox.showinfo("Rename", "Select exactly one item.")
            return
        current = lib_tree.item(str(ids[0]), "values")[0]
        name = simpledialog.askstring("Rename", "New name:", initialvalue=current, parent=root)
        if name:
            guarded(library.rename, ids[0], name)

    def lib_set_type():
        ids = selected_ids()
        if not ids:
            return
        type_ = simpledialog.askstring("Change type", "New type:", parent=root)
        if type_:
            guarded(library.set_type, ids, type_)

    def lib_remove(ignore: bool):
        ids = selected_ids()
        if not ids:
            return
        if ignore:
            message = f"Remove {len(ids)} item(s) and never find them again?"
        else:
            message = (
                f"Remove {len(ids)} item(s) from the local library?\n"
                "They are found again on the next scan if a source still matches "
                "(use Ignore to prevent that). The server keeps its copy."
            )
        if messagebox.askyesno("Confirm", message):
            guarded(library.ignore if ignore else library.remove, ids)

    search.trace_add("write", refresh_library)
    type_box.bind("<<ComboboxSelected>>", refresh_library)
    add_buttons(
        lib_tab,
        [
            ("Add", lib_add),
            ("Rename", lib_rename),
            ("Change type", lib_set_type),
            ("Remove", lambda: lib_remove(False)),
            ("Ignore", lambda: lib_remove(True)),
            ("Refresh", refresh_library),
        ],
    ).pack(anchor="w")

    # ----- Ignored tab -----

    ign_tab = ttk.Frame(notebook, padding=6)
    notebook.add(ign_tab, text="Ignored")
    ttk.Label(
        ign_tab, text="The client skips these paths and everything inside them."
    ).pack(anchor="w")
    ign_list = tk.Listbox(ign_tab, height=12, width=90, selectmode="extended")
    ign_list.pack(fill="both", expand=True, pady=4)

    def refresh_ignored():
        ign_list.delete(0, "end")
        for path in library.get_ignored(conn):
            ign_list.insert("end", path)

    def ign_add():
        path = filedialog.askdirectory(parent=root)
        if path:
            guarded(library.ignore_path, path)

    def ign_remove():
        paths = [ign_list.get(i) for i in ign_list.curselection()]
        if paths:
            guarded(library.unignore, paths)

    add_buttons(
        ign_tab, [("Ignore a folder", ign_add), ("Stop ignoring", ign_remove)]
    ).pack(anchor="w")

    refresh_sources()
    refresh_library()
    refresh_ignored()
    root.mainloop()


def main():
    conn = library.connect()
    try:
        if "--cli" not in sys.argv:
            try:
                import tkinter
            except ImportError:
                print("tkinter is not installed, using the text menu instead.")
            else:
                try:
                    return gui(conn)
                except tkinter.TclError as e:
                    print(f"GUI unavailable ({e}), using the text menu instead.")
        cli(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
