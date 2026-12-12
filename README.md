# firefox-session-urls

[![CI](https://github.com/YamYamM/firefox-session-urls/actions/workflows/ci.yml/badge.svg)](https://github.com/YamYamM/firefox-session-urls/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](#)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![mypy: strict](https://img.shields.io/badge/mypy-strict-blue.svg)](https://mypy-lang.org/)

Extract the active URL (and metadata) of every tab from a Firefox `.jsonlz4` session backup — safely, offline, and with **zero runtime dependencies**.

---

## Features

- **Pure Python standard library** — decodes Mozilla's `mozLz4` format directly without needing `lz4` or native extensions.
- **Read-only & safe by default** — never modifies the source backup, refuses to overwrite the input file, and refuses to clobber existing outputs unless `--force` is passed.
- **Auto-discovery** — find your latest Firefox session backup automatically with `--auto` or target a specific profile with `--profile`.
- **Flexible output formats** — export as plain text (`txt`), Markdown links (`md`), `json`, or `csv`, with optional window grouping and tab titles.
- **Filtering** — deduplicate URLs (`--unique`), skip internal Firefox pages (`--exclude-internal`), or include recently closed tabs/windows (`--include-closed`).
- **Pipeline-friendly** — write straight to `stdout` with `-o -` or suppress `stdout` when saving to a file with `-q`.

## Installation

### From GitHub

```sh
pip install git+https://github.com/YamYamM/firefox-session-urls.git
```

Or with [`pipx`](https://pipx.pypa.io/):

```sh
pipx install git+https://github.com/YamYamM/firefox-session-urls.git
```

### Local / Development

```sh
git clone https://github.com/YamYamM/firefox-session-urls.git
cd firefox-session-urls
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Quickstart

```sh
# Extract URLs from a specific session backup
firefox-session-urls path/to/recovery.jsonlz4

# Auto-detect your latest Firefox session and print unique, non-internal URLs to stdout
firefox-session-urls --auto -o - --unique --exclude-internal

# Export open and recently closed tabs as Markdown grouped by window
firefox-session-urls --auto --format md --group-by-window --include-closed -o tabs.md

# Export full tab metadata as JSON without printing to stdout
firefox-session-urls --profile default-release --format json -q -o tabs.json
```

You can also invoke the package as a module:

```sh
python -m firefox_session_urls --auto -o -
```

## CLI Reference

| Option | Description |
| --- | --- |
| `session_file` | Path to a Firefox `.jsonlz4` backup (omit when using `--auto` or `--profile`) |
| `--auto` | Auto-locate the most recently updated Firefox session backup |
| `--profile NAME` | Auto-locate the session backup for a profile matching `NAME` |
| `-o`, `--output PATH` | Output file path, or `-` for stdout only (default: `<session-file-name>-urls.<format>`) |
| `--force` | Overwrite the output file if it already exists |
| `-q`, `--quiet` | Suppress printing extracted output to stdout when writing to a file |
| `--format {txt,md,json,csv}` | Output format (default: `txt`) |
| `--unique` | Deduplicate URLs while preserving first-seen order |
| `--exclude-internal` | Skip internal Firefox URLs (`about:`, `moz-extension:`, `chrome:`, `resource:`) |
| `--include-closed` | Include recently closed tabs (`_closedTabs`) and closed windows (`_closedWindows`) |
| `--include-titles` | Include tab titles in `txt` output (`<title>\t<url>`) |
| `--group-by-window` | Group `txt` or `md` output by window |

## Python API

```python
import json
from pathlib import Path
from firefox_session_urls import decompress_mozlz4, extract_tabs, find_session_file, format_tabs

session_path = find_session_file()  # or Path("recovery.jsonlz4")
session = json.loads(decompress_mozlz4(session_path.read_bytes()).decode("utf-8"))

tabs = extract_tabs(session, exclude_internal=True, unique=True)
print(format_tabs(tabs, fmt="md", group_by_window=True))
```

## Where Firefox Stores Session Backups

When using `--auto` or `--profile`, `firefox-session-urls` looks for `recovery.jsonlz4` (falling back to `recovery.baklz4` and `previous.jsonlz4`) inside `sessionstore-backups/` under standard profile directories:

| OS | Default Profile Directory |
| --- | --- |
| **macOS** | `~/Library/Application Support/Firefox/Profiles/` |
| **Linux** | `~/.mozilla/firefox/` (plus Snap & Flatpak paths) |
| **Windows** | `%APPDATA%\Mozilla\Firefox\Profiles\` |

## Development

```sh
make venv    # create .venv and install dev dependencies
make test    # run pytest
make lint    # run ruff check, ruff format --check, and mypy (strict)
make format  # auto-format with ruff
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines and [CHANGELOG.md](CHANGELOG.md) for release history.

## License

MIT — see [LICENSE](LICENSE).
