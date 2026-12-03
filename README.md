# firefox-session-urls

Extract the current URL of each tab from a Firefox `.jsonlz4` session backup.
The input is read-only; existing output files are never overwritten without `--force`.
No runtime dependencies (standard library only).

## Setup

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Usage

```sh
firefox-session-urls path/to/recovery.jsonlz4 [-o urls.txt] [--force]
# or
python -m firefox_session_urls path/to/recovery.jsonlz4
```

## Development

```sh
pytest
ruff check . && ruff format --check .
mypy
```
