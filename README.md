# syncG client

A small Python client that finds the games and media on your machine and syncs the list to a syncG server. It only sends metadata (name, path, type, last-modified time). Your files are never uploaded.

## How it works

1. Scans the folders you configured.
2. Stores what it finds in a local SQLite database (`sync.db`).
3. Registers you with the server on first run, then reuses the saved token.
4. Sends the list to the server.

The database lives in your app-data folder:

| OS | Location |
|---|---|
| Linux | `~/.local/share/syncG` (or `$XDG_DATA_HOME/syncG`) |
| macOS | `~/Library/Application Support/syncG` |
| Windows | `%APPDATA%\syncG` |

## Quick start

```bash
export SYNCG_SERVER=http://127.0.0.1:8000
export SYNCG_PATHES=~/Games:~/Downloads/games   # use ';' on Windows
python client.py
```

With no configuration, it scans `~/sync`.

## Configuration

| Variable | Meaning | Default |
|---|---|---|
| `SYNCG_SERVER` | Server URL | `http://127.0.0.1:8000` |
| `SYNCG_PATHES` | Folders to scan, separated by `:` (`;` on Windows) | `~/sync` |
| `SYNCG_REG` | Regex patterns for the regex method | none |
| `SYNCG_NAME` | Name to register with | `$USERNAME` or your login name |

Sources saved from `settings.py` take priority over the variables above.

### Multiple servers

The token is stored per server URL, so you can switch `SYNCG_SERVER` between, say, `http://127.0.0.1:8000` and your cloud server without touching the database. Each server registers you once, the first time you sync to it.

## Finding methods

Each source (path) can use its own method:

- **folders**: every sub-folder is an item (default).
- **regex**: folders whose full path matches the regex are containers, and their sub-folders are the items.
- **redwn**: a folder starting with `_` is only a container and is searched inside; any other folder is an item. Files matching the type's suffixes count too.
- **suffix**: every file, searched recursively, whose name matches one of the suffixes (`.mp3`, `.tar.*`, ...). Matching is case-insensitive.

Ready-made types (music, video, games, os) come with default suffixes.

## Ignoring things

- **Prefix with `!`**: any file or folder whose name starts with `!` is skipped by every method. It is not added, not counted, and never searched inside.
  `!old-games/` and `!setup.exe` are skipped; `_collection/` is still searched.
- **Ignore list**: entries removed with `library.py ignore` are skipped from then on.

## Managing your library

`library.py` works on the local database (the Library tab in `settings.py` uses it too):

```bash
python library.py list --type games --search zelda
python library.py add ~/Games/Foo --type games --name "Foo"
python library.py rename 12 "New name"
python library.py set-type music 3 4 5
python library.py remove 7
python library.py ignore 8
python library.py ignored
python library.py unignore ~/Games/Bar
```

Renames and type changes reach the server on the next run. Removals are local only.

## Requirements

Python 3.11 or newer and nothing else. It uses only the standard library.
