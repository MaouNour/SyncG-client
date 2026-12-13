#!/usr/bin/env python
"""Manage the games / media the client has stored locally.

settings.py (Library tab) talks to this module, but it also works on its own:

    python library.py list [--type T] [--search TEXT]
    python library.py add PATH [--type T] [--name NAME]
    python library.py rename ID NAME
    python library.py set-type TYPE ID [ID ...]
    python library.py remove ID [ID ...]      # re-found on the next scan if a source still matches
    python library.py ignore ID [ID ...]      # remove and never find it again
    python library.py ignored                 # list ignored paths
    python library.py unignore PATH [PATH ...]

Changes are made to the client's local database. Renames / type changes reach the
server on the next client run; removals are local only (the server has no delete yet).
"""
import argparse
import json
import os
import sqlite3
import uuid
from datetime import UTC, datetime

import client  # the client script, must be in the same folder


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(client.database_file)
    conn.row_factory = sqlite3.Row
    for statement in client.create_tables_statments:
        conn.execute(statement)
    client.ensure_type_column(conn)
    conn.commit()
    return conn


def _marks(ids: list[int]) -> str:
    return ",".join("?" * len(ids))


def _clean_type(type_: str) -> str:
    type_ = type_.strip().lower()
    if not type_:
        raise ValueError("type is empty")
    return type_


# ---------- entries ----------


def list_entries(conn, type_: str | None = None, search: str = "") -> list[sqlite3.Row]:
    sql = "SELECT id, name, type, path, last_modified FROM games WHERE 1=1"
    args: list[str] = []
    if type_:
        sql += " AND type = ?"
        args.append(type_)
    if search:
        sql += " AND (name LIKE ? OR path LIKE ?)"
        args += [f"%{search}%"] * 2
    return conn.execute(sql + " ORDER BY type, name COLLATE NOCASE", args).fetchall()


def types(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT DISTINCT type FROM games ORDER BY type")]


def add_entry(conn, path: str, type_: str, name: str | None = None) -> None:
    """Add something by hand (file or folder). Stays in the library even if no source finds it."""
    if not path.strip():
        raise ValueError("path is empty")
    type_ = _clean_type(type_)
    path = os.path.abspath(os.path.expanduser(path.strip()))
    when = (
        datetime.fromtimestamp(os.path.getmtime(path), UTC)
        if os.path.exists(path)
        else datetime.now(UTC)
    )
    try:
        conn.execute(
            "INSERT INTO games(uuid, name, path, last_modified, ADDED_AT, type) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                (name or "").strip() or os.path.basename(path) or path,
                path,
                when.isoformat(),
                datetime.now(UTC).isoformat(),
                type_,
            ),
        )
    except sqlite3.IntegrityError as e:
        raise ValueError("that path is already in the library") from e
    conn.commit()


def rename(conn, entry_id: int, name: str) -> None:
    name = name.strip()
    if not name:
        raise ValueError("name is empty")
    conn.execute("UPDATE games SET name = ? WHERE id = ?", (name, entry_id))
    conn.commit()


def set_type(conn, ids, type_: str) -> None:
    type_ = _clean_type(type_)
    ids = list(ids)
    if ids:
        conn.execute(
            f"UPDATE games SET type = ? WHERE id IN ({_marks(ids)})", [type_, *ids]
        )
        conn.commit()


def remove(conn, ids) -> None:
    ids = list(ids)
    if ids:
        conn.execute(f"DELETE FROM games WHERE id IN ({_marks(ids)})", ids)
        conn.commit()


# ---------- ignored paths (the client skips these, and anything inside them) ----------


def get_ignored(conn) -> list[str]:
    return json.loads(client.get_config(conn, "ignored") or "[]")


def _set_ignored(conn, paths) -> None:
    client.set_config(conn, "ignored", json.dumps(sorted(set(paths))))


def ignore(conn, ids) -> None:
    """Remove entries and make the client skip them from now on."""
    ids = list(ids)
    if not ids:
        return
    paths = [
        r["path"]
        for r in conn.execute(
            f"SELECT path FROM games WHERE id IN ({_marks(ids)})", ids
        )
    ]
    _set_ignored(conn, get_ignored(conn) + paths)
    remove(conn, ids)


def ignore_path(conn, path: str) -> None:
    if not path.strip():
        raise ValueError("path is empty")
    path = os.path.abspath(os.path.expanduser(path.strip()))
    _set_ignored(conn, get_ignored(conn) + [path])


def unignore(conn, paths) -> None:
    drop = set(paths)
    _set_ignored(conn, [p for p in get_ignored(conn) if p not in drop])


# ---------- CLI ----------


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Manage the client's local games / media")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list")
    p.add_argument("--type")
    p.add_argument("--search", default="")
    p = sub.add_parser("add")
    p.add_argument("path")
    p.add_argument("--type", default=client.GAME_TYPE)
    p.add_argument("--name")
    p = sub.add_parser("rename")
    p.add_argument("id", type=int)
    p.add_argument("name")
    p = sub.add_parser("set-type")
    p.add_argument("type")
    p.add_argument("ids", type=int, nargs="+")
    for cmd in ("remove", "ignore"):
        p = sub.add_parser(cmd)
        p.add_argument("ids", type=int, nargs="+")
    sub.add_parser("ignored")
    p = sub.add_parser("unignore")
    p.add_argument("paths", nargs="+")

    args = ap.parse_args(argv)
    conn = connect()
    try:
        if args.cmd == "list":
            rows = list_entries(conn, args.type, args.search)
            for r in rows:
                print(f"{r['id']:>5}  [{r['type']}] {r['name']}  ({r['path']})")
            print(f"{len(rows)} item(s)")
        elif args.cmd == "add":
            add_entry(conn, args.path, args.type, args.name)
        elif args.cmd == "rename":
            rename(conn, args.id, args.name)
        elif args.cmd == "set-type":
            set_type(conn, args.ids, args.type)
        elif args.cmd == "remove":
            remove(conn, args.ids)
        elif args.cmd == "ignore":
            ignore(conn, args.ids)
        elif args.cmd == "ignored":
            print("\n".join(get_ignored(conn)) or "(nothing ignored)")
        elif args.cmd == "unignore":
            unignore(conn, args.paths)
    except ValueError as e:
        raise SystemExit(f"Error: {e}") from e
    finally:
        conn.close()


if __name__ == "__main__":
    main()
