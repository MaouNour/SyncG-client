#!/usr/bin/env python
import fnmatch
import getpass
import json
import os
import platform
import re
import sqlite3
import sys
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path

app_name = "syncG"
# Engine / Framework / Cracks (file or dirs that implies this is a game dir)
GAME_CHILDREN = {
    # Unity
    "UnityPlayer.dll",
    "UnityCrashHandler.dll",
    "UnityCrashHandler64.dll",
    "BuildPlayer.pdb",
    # Unreal
    "Binaries",
    # Godot
    "godot.exe",
    "godot",
    # Source
    "srcds_run",
    "csgo",
    "cs2",
    # CryEngine
    "CryEngine",
    # id Tech
    "game.rsf",
    "pak0.pk4",
    "vpk",
    # RPG Maker
    "RPG_RT.exe",
    "RPGMV.exe",
    "RPGMZ.exe",
    "RPRTA.exe",
    # Ren'Py
    "renpy",
    "renpy.sh",
    # Bevy
    "bevy",
    # steam_settings
    "steam_settings",
    "steam_appid.txt",
    "steam_interfaces.txt",
    "configs.user.ini",
    "configs.app.ini",
    "steam_api.dll",
    "steam_api64.dll",
    "Steamworks_x64.dll",
    # virus_checks
    "clamav.scan",
    # lutris cache
    "GLCache",
}


def get_app_data_path() -> str:
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA"), app_name)
    elif sys.platform == "darwin":
        return os.path.join(
            os.path.expanduser("~"), "Library", "Application Support", app_name
        )
    else:
        xdg_data = os.environ.get(
            "XDG_DATA_HOME", os.path.expanduser("~/.local/share/")
        )
        return os.path.join(xdg_data, app_name)


def get_games_pathes_ENV() -> list[str]:
    env = os.environ.get("SYNCG_PATHES", "")
    paths = [p for p in env.split(os.pathsep) if p]
    default_paths = [os.path.join(Path.home(), "sync")]
    return paths if paths else default_paths


def regex_prefix(pattern: str) -> str:
    """Literal part of the regex up to the last '/' before the first special char."""
    m = re.search(r"[.*?+\[\](){}|^$\\]", pattern)
    lit = pattern[: m.start()] if m else pattern
    return lit[: lit.rfind("/") + 1]


def get_games_pathes_REGEX(raw: list[str] | None = None, suffixes: list[str] | None = None) -> list[str]:
    if raw is None:
        raw = os.environ.get("SYNCG_REG", "").split(os.pathsep)
    patterns = [re.compile(p) for p in raw if p]
    games = []

    for pat in patterns:
        prefix = regex_prefix(pat.pattern)
        if not os.path.isdir(prefix):
            continue
        for root, dirs, files in os.walk(prefix):
            dirs[:] = [d for d in dirs if not is_hidden(d)]
            files = [f for f in files if not is_hidden(f)]
            r = root.replace(os.sep, "/").rstrip("/")
            if pat.fullmatch(r + "/") or pat.fullmatch(r):
                # matched folder = container: its subfolders (and suffix files) are the items
                games.extend(os.path.join(root, f) for f in files if has_suffix(f, suffixes or []))
                games.extend(os.path.join(root, d) for d in sorted(dirs))
                dirs[:] = []  # don't descend further
    return games

def is_game_folder(path: str) -> bool:
    p = Path(path)
    if not p.is_dir():
        return False
    try:
        entries = list(p.iterdir())
    except PermissionError:
        return False
    names = {e.name.lower() for e in entries}
    GAME_CHILDREN_LOWER = {s.lower() for s in GAME_CHILDREN}
    if names & GAME_CHILDREN_LOWER and p.name.lower() != "steam_settings":
        return True
    has_exe = any(e.is_file() and e.suffix.lower() in (".exe") for e in entries)
    if has_exe:
        return True
    if not has_exe:
        for e in entries:
            if e.is_file() and os.access(e, os.X_OK):
                has_exe = True
                break
        if not has_exe:
            return False
    return False


def find_unmanaged_games(root: str, known: set[str]) -> list[str]:
    """Walk `root`, return paths that look like games and aren't in `known`."""
    known = {os.path.realpath(p) for p in known}
    results: list[str] = []

    for dirpath, dirs, _files in os.walk(root):
        dirs[:] = [d for d in dirs if not is_hidden(d)]
        real = os.path.realpath(dirpath)
        if real in known:
            dirs[:] = []
            continue

        if is_game_folder(dirpath):
            results.append(dirpath)
            dirs[:] = []  # don't descend into a detected game

    return results


IGNORE_PREFIX = "!"


def is_hidden(name: str) -> bool:
    """NEW: files / folders starting with '!' are ignored by every method."""
    return name.startswith(IGNORE_PREFIX)


def list_dir(path: str | Path) -> tuple[list[str], list[str]]:
    p = Path(path)
    files = sorted(e.name for e in p.iterdir() if e.is_file() and not is_hidden(e.name))
    dirs = sorted(e.name for e in p.iterdir() if e.is_dir() and not is_hidden(e.name))
    return files, dirs


def has_suffix(name: str, suffixes: list[str]) -> bool:
    """NEW: '.mp3' matches 'a.MP3'; wildcards work too ('.tar.*' matches 'a.tar.gz')."""
    name = name.lower()
    return any(fnmatch.fnmatchcase(name, "*" + s.lower()) for s in suffixes)


os_name = platform.system()
os.makedirs(get_app_data_path(), exist_ok=True)
database_file = os.path.join(get_app_data_path(), "sync.db")
SERVER_URL = os.environ.get("SYNCG_SERVER", "http://127.0.0.1:8000").rstrip("/")
GAME_TYPE = "games"  # CHANGED: type name; the server creates it if it doesn't exist
game_paths = get_games_pathes_ENV()
create_tables_statments = [
    """
        CREATE TABLE IF NOT EXISTS games(
        id INTEGER PRIMARY KEY,
        uuid TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        path TEXT NOT NULL UNIQUE,
        last_modified DATE NOT NULL,
        ADDED_AT DATE
        );
    """,
    """
        CREATE TABLE IF NOT EXISTS config(
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
        );
    """,
]


def ensure_type_column(conn):
    """NEW: older databases don't have the games.type column yet."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(games)")]
    if "type" not in cols:
        conn.execute("ALTER TABLE games ADD COLUMN type TEXT NOT NULL DEFAULT 'games'")


def create_tables(conn):
    cursor = conn.cursor()
    for s in create_tables_statments:
        cursor.execute(s)
    ensure_type_column(conn)
    conn.commit()
    print("Tables Created Successfully")


def add_games(conn, game, type_name: str = GAME_TYPE):
    """Insert a game / media path into the local db (or refresh its last_modified).
    CHANGED: stores the type; name and type are kept on conflict so edits made in
    library.py stick."""
    now = datetime.now(UTC).isoformat()
    modified = datetime.fromtimestamp(os.path.getmtime(game), UTC).isoformat()
    conn.execute(
        """
        INSERT INTO games(uuid, name, path, last_modified, ADDED_AT, type)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(path) DO UPDATE SET
            last_modified = excluded.last_modified
        """,
        (str(uuid.uuid4()), os.path.basename(game), game, modified, now, type_name),
    )
    conn.commit()


def get_games_list(paths: list[str] | None = None, suffixes: list[str] | None = None) -> list[str]:
    games = []
    for path in paths or game_paths:
        if not os.path.isdir(path):
            continue
        files, dirs = list_dir(path)
        games.extend(os.path.join(path, f) for f in files if has_suffix(f, suffixes or []))
        games.extend(os.path.join(path, d) for d in dirs)
    return games


# NEW: "redwn way"
def get_games_list_REDWN(
    paths: list[str] | None = None, suffixes: list[str] | None = None
) -> list[str]:
    """A folder starting with '_' is only a container (recurse into it),
    any other folder is taken as a game. CHANGED: files matching `suffixes`
    (.exe, .zip, .tar.* ...) are games too."""
    games = []
    seen: set[str] = set()

    def walk(path: str):
        real = os.path.realpath(path)
        if real in seen:  # guards against symlink loops
            return
        seen.add(real)
        try:
            files, dirs = list_dir(path)
        except OSError:
            return
        games.extend(os.path.join(path, f) for f in files if has_suffix(f, suffixes or []))
        for d in dirs:
            full = os.path.join(path, d)
            if d.startswith("_"):
                walk(full)
            else:
                games.append(full)

    for path in paths or game_paths:
        if os.path.isdir(path):
            walk(path)
    return games


# NEW: "suffix way"
def get_files_by_suffix(paths: list[str], suffixes: list[str]) -> list[str]:
    """Every file under `paths` (recursively) whose name ends with one of `suffixes`."""
    found = []
    for path in paths:
        if not os.path.isdir(path):
            continue
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if not is_hidden(d)]
            found.extend(
                os.path.join(root, f)
                for f in files
                if not is_hidden(f) and has_suffix(f, suffixes)
            )
    return found


def get_config(conn, key: str) -> str | None:
    row = conn.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def set_config(conn, key: str, value: str):
    conn.execute(
        "INSERT INTO config(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


# NEW: game-finding methods, selectable per source from settings.py
METHODS = {
    "folders": "every sub-folder of the path is an item (default)",
    "regex": "folders whose full path matches the regex (put the regex in `path`)",
    "redwn": "folders starting with '_' are recursed into, any other folder is an item; "
    "files matching the suffixes are items too",
    "suffix": "every file (recursively) whose name matches one of the suffixes",
}

# NEW: ready-made setups (type name -> method + default suffixes)
PRESETS = {
    "music": {
        "method": "suffix",
        "suffixes": [".mp3", ".flac", ".wav", ".ogg", ".opus", ".m4a", ".aac", ".wma", ".aiff", ".ape"],
    },
    "video": {
        "method": "suffix",
        "suffixes": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v", ".mpg", ".mpeg"],
    },
    "games": {
        "method": "redwn",
        "suffixes": [".exe", ".zip", ".tar.*", ".7z", ".rar", ".iso",".nsp",".xci",".nup",".pkg"],
    },
    "os": {
        "method": "suffix",
        "suffixes": [".iso", ".img", ".wim", ".esd", ".qcow2", ".vdi", ".vmdk", ".vhd", ".vhdx"],
    },
}


def default_sources() -> list[dict]:
    """Used when settings.py hasn't saved any source: the old env-var behaviour."""
    sources = [{"path": p, "method": "folders", "type": GAME_TYPE} for p in game_paths]
    for r in os.environ.get("SYNCG_REG", "").split(os.pathsep):
        if r:
            sources.append({"path": r, "method": "regex", "type": GAME_TYPE})
    return sources


def is_ignored(path: str, ignored: list[str]) -> bool:
    real = os.path.realpath(path)
    return any(real == i or real.startswith(i + os.sep) for i in ignored)


def find_games(conn) -> list[tuple[str, str]]:
    """CHANGED: returns (path, type) for every source saved by settings.py.
    Each source is {"path", "method", "type", "suffixes"} so every path can use its
    own method (and a method can have several paths)."""
    sources = json.loads(get_config(conn, "sources") or "[]") or default_sources()
    ignored = [os.path.realpath(p) for p in json.loads(get_config(conn, "ignored") or "[]")]
    found: dict[str, str] = {}
    for src in sources:
        path, method = src["path"], src.get("method", "folders")
        type_ = src.get("type", GAME_TYPE)
        suffixes = (
            src["suffixes"]
            if "suffixes" in src
            else PRESETS.get(type_, {}).get("suffixes", [])
        )
        if method == "regex":
            items = get_games_pathes_REGEX([path],suffixes)
        elif method == "redwn":
            items = get_games_list_REDWN([path], suffixes)
        elif method == "suffix":
            items = get_files_by_suffix([path], suffixes)
        else:
            items = get_games_list([path] ,suffixes)
        for item in items:
            if not is_hidden(os.path.basename(item)) and not is_ignored(item, ignored):
                found.setdefault(item, type_)  # first source wins if paths overlap
    return list(found.items())


def api_post(path: str, payload: dict, token: str | None = None) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": f"{app_name}/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        SERVER_URL + path,
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{path} failed ({e.code}): {e.read().decode()}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Cannot reach server {SERVER_URL}: {e.reason}") from e


def ensure_registered(conn) -> str|None:
    """Register this user (by USERNAME) on first run, reuse the saved token after."""
    # CHANGED: identified by the USERNAME env var (was the hostname)
    name = (os.environ.get("SYNCG_NAME") or os.environ.get("USERNAME") or getpass.getuser())[:50]
    # a saved token only belongs to the name it was registered with
    # CHANGED: one name/token pair per server, so switching SYNCG_SERVER just works
    name_key, token_key = f"name:{SERVER_URL}", f"token:{SERVER_URL}"
    token = get_config(conn, token_key) if get_config(conn, name_key) == name else None

    res = api_post("/register", {"name": name, "token": token})

    if res["created"]:
        set_config(conn, name_key, res["name"])
        set_config(conn, token_key, res["token"])
        print(f"Registered as '{res['name']}'")
        return res["token"]

    return token


def sync_games(conn, token: str|None):
    rows = conn.execute(
        "SELECT uuid, name, type, path, last_modified FROM games"
    ).fetchall()
    entries = [
        {
            "uuid": u,
            "name": n,
            "type": t,  # CHANGED: per-row type
            "path": p,
            "last_modified": lm,
        }
        for u, n, t, p, lm in rows
    ]
    res = api_post("/sync", {"entries": entries}, token)
    print(
        f"Synced {res['total']} games ({res['created']} new, {res['updated']} updated)"
    )


def main():
    try:
        with sqlite3.connect(database_file) as conn:
            create_tables(conn)  ## create tables if not exists
            for game, type_name in find_games(conn):  # CHANGED: was get_games_list()
                add_games(conn, game, type_name)
            token = ensure_registered(conn)
            sync_games(conn, token)
    except sqlite3.OperationalError as e:
        print("Failed to open database", e)
    except RuntimeError as e:
        print(e)
        sys.exit(1)


if __name__ == "__main__":
    main()
