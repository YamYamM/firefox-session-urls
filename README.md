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

### Options

- `--auto`: Auto-locate the most recently updated Firefox session backup in standard profile directories.
- `--profile NAME`: Auto-locate the session backup for a Firefox profile matching `NAME`.
- `-o PATH`, `--output PATH`: Output file path, or `-` for stdout only (default: `<session-file-name>-urls.<format>` in the current directory).
- `--force`: Overwrite the output file if it already exists.
- `-q`, `--quiet`: Suppress printing extracted output to stdout when writing to a file.
- `--format {txt,md,json,csv}`: Output format (default: `txt`).
- `--unique`: Deduplicate URLs while preserving order.
- `--exclude-internal`: Skip internal Firefox URLs (`about:`, `moz-extension:`, `chrome:`, `resource:`).
- `--include-closed`: Include recently closed tabs and closed windows.
- `--include-titles`: Include tab titles in `txt` output (`<title>\t<url>`).
- `--group-by-window`: Group `txt` or `md` output by window.

### Examples

```sh
# Auto-detect your latest Firefox session and print unique non-internal URLs to stdout
firefox-session-urls --auto -o - --unique --exclude-internal

# Export open and closed tabs as Markdown grouped by window
firefox-session-urls path/to/recovery.jsonlz4 --format md --group-by-window --include-closed -o tabs.md
```

## Development

```sh
pytest
ruff check . && ruff format --check .
mypy
```
