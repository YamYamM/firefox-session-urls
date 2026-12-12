"""Extract the current URL from each tab in a Firefox .jsonlz4 session backup.

The input file is opened read-only. By default, URLs are written to
<session-file-name>-urls.<format> in the current directory. Existing output files
are never overwritten unless --force is supplied.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import struct
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

MAGIC = b"mozLz40\0"
HEADER_SIZE = 12  # 8-byte magic plus 4-byte uncompressed size (little-endian)
MAX_UNCOMPRESSED_SIZE = 512 * 1024 * 1024
INTERNAL_URL_PREFIXES = ("about:", "moz-extension:", "chrome:", "resource:")
SESSION_BACKUP_NAMES = ("recovery.jsonlz4", "recovery.baklz4", "previous.jsonlz4")
OUTPUT_FORMATS = ("txt", "md", "json", "csv")


class SessionFileError(Exception):
    """Raised when a Firefox session file is malformed or unsupported."""


@dataclass(frozen=True)
class TabInfo:
    """Metadata for a single tab extracted from a Firefox session."""

    url: str
    title: str = ""
    window: int = 1
    pinned: bool = False
    closed: bool = False


def decompress_mozlz4(data: bytes) -> bytes:
    """Decompress Mozilla's mozLz4 wrapper containing a raw LZ4 block."""
    if len(data) < HEADER_SIZE:
        raise SessionFileError("File is too short to be a Firefox mozLz4 file.")
    if data[:8] != MAGIC:
        raise SessionFileError("Missing mozLz4 header. Choose a Firefox .jsonlz4 session backup.")

    expected_size = struct.unpack_from("<I", data, 8)[0]
    if expected_size > MAX_UNCOMPRESSED_SIZE:
        raise SessionFileError(
            f"Session declares {expected_size:,} uncompressed bytes, above the "
            f"script's {MAX_UNCOMPRESSED_SIZE:,}-byte safety limit."
        )

    compressed = memoryview(data)[HEADER_SIZE:]
    output = bytearray()
    pos = 0

    while pos < len(compressed):
        token = compressed[pos]
        pos += 1

        literal_length = token >> 4
        if literal_length == 15:
            while True:
                if pos >= len(compressed):
                    raise SessionFileError("Truncated LZ4 literal length.")
                extra = compressed[pos]
                pos += 1
                literal_length += extra
                if extra != 255:
                    break

        if literal_length > len(compressed) - pos:
            raise SessionFileError("LZ4 literal data extends past the end of the file.")
        if len(output) + literal_length > expected_size:
            raise SessionFileError("LZ4 data exceeds the declared uncompressed size.")

        output.extend(compressed[pos : pos + literal_length])
        pos += literal_length

        # The final LZ4 sequence contains literals only and ends here.
        if pos == len(compressed):
            break

        if pos + 2 > len(compressed):
            raise SessionFileError("Truncated LZ4 match offset.")
        offset = compressed[pos] | (compressed[pos + 1] << 8)
        pos += 2
        if offset == 0 or offset > len(output):
            raise SessionFileError("Invalid LZ4 match offset.")

        match_length = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                if pos >= len(compressed):
                    raise SessionFileError("Truncated LZ4 match length.")
                extra = compressed[pos]
                pos += 1
                match_length += extra
                if extra != 255:
                    break

        if len(output) + match_length > expected_size:
            raise SessionFileError("LZ4 data exceeds the declared uncompressed size.")

        if offset >= match_length:
            start = len(output) - offset
            output.extend(output[start : start + match_length])
        else:
            # Copy one byte at a time because LZ4 matches may overlap their source.
            for _ in range(match_length):
                output.append(output[-offset])

    if len(output) != expected_size:
        raise SessionFileError(
            f"Decompressed size mismatch: expected {expected_size:,} bytes, "
            f"got {len(output):,}. The file may be incomplete or damaged."
        )
    return bytes(output)


def _current_tab_entry(tab: Any) -> tuple[str, str] | None:
    """Return a tab's selected history entry (url, title), if present."""
    if not isinstance(tab, dict):
        return None
    entries = tab.get("entries")
    if not isinstance(entries, list) or not entries:
        return None

    index = tab.get("index")
    if isinstance(index, int) and not isinstance(index, bool) and 1 <= index <= len(entries):
        entry = entries[index - 1]
    else:
        # If the saved index is missing or invalid, use the latest saved entry.
        entry = entries[-1]

    if not isinstance(entry, dict):
        return None
    url = entry.get("url")
    if not isinstance(url, str) or not url:
        return None
    raw_title = entry.get("title")
    title = raw_title if isinstance(raw_title, str) else ""
    return url, title


def current_tab_url(tab: Any) -> str | None:
    """Return a tab's selected history entry URL, if present."""
    entry = _current_tab_entry(tab)
    return entry[0] if entry is not None else None


def _collect_window_tabs(
    window: Any,
    window_index: int,
    *,
    include_closed: bool,
    window_closed: bool,
) -> list[TabInfo]:
    if not isinstance(window, dict):
        return []
    result: list[TabInfo] = []

    tabs = window.get("tabs")
    if isinstance(tabs, list):
        for tab in tabs:
            entry = _current_tab_entry(tab)
            if entry is not None:
                pinned = bool(tab.get("pinned", False)) if isinstance(tab, dict) else False
                result.append(
                    TabInfo(
                        url=entry[0],
                        title=entry[1],
                        window=window_index,
                        pinned=pinned,
                        closed=window_closed,
                    )
                )

    if include_closed:
        closed_tabs = window.get("_closedTabs")
        if isinstance(closed_tabs, list):
            for closed_tab in closed_tabs:
                tab_state = (
                    closed_tab.get("state")
                    if isinstance(closed_tab, dict) and isinstance(closed_tab.get("state"), dict)
                    else closed_tab
                )
                entry = _current_tab_entry(tab_state)
                if entry is not None:
                    pinned = bool(tab_state.get("pinned", False)) if isinstance(tab_state, dict) else False
                    result.append(
                        TabInfo(
                            url=entry[0],
                            title=entry[1],
                            window=window_index,
                            pinned=pinned,
                            closed=True,
                        )
                    )

    return result


def extract_tabs(
    session: Any,
    *,
    include_closed: bool = False,
    exclude_internal: bool = False,
    unique: bool = False,
) -> list[TabInfo]:
    """Collect selected tab entries in window/tab order with optional filtering."""
    if not isinstance(session, dict):
        raise SessionFileError("The decompressed session data is not a JSON object.")
    windows = session.get("windows")
    if not isinstance(windows, list):
        raise SessionFileError("No Firefox windows list was found in the session data.")

    raw_tabs: list[TabInfo] = []
    window_index = 0
    for window in windows:
        window_index += 1
        raw_tabs.extend(
            _collect_window_tabs(
                window,
                window_index,
                include_closed=include_closed,
                window_closed=False,
            )
        )

    if include_closed:
        closed_windows = session.get("_closedWindows")
        if isinstance(closed_windows, list):
            for window in closed_windows:
                window_index += 1
                raw_tabs.extend(
                    _collect_window_tabs(
                        window,
                        window_index,
                        include_closed=True,
                        window_closed=True,
                    )
                )

    tabs: list[TabInfo] = []
    seen_urls: set[str] = set()
    for tab in raw_tabs:
        if exclude_internal and tab.url.startswith(INTERNAL_URL_PREFIXES):
            continue
        if unique:
            if tab.url in seen_urls:
                continue
            seen_urls.add(tab.url)
        tabs.append(tab)
    return tabs


def extract_tab_urls(session: Any) -> list[str]:
    """Collect one selected URL per open tab, in window/tab order."""
    return [tab.url for tab in extract_tabs(session)]


def firefox_profile_dirs() -> list[Path]:
    """Return standard Firefox profile parent directories for the current OS."""
    home = Path.home()
    if sys.platform == "darwin":
        return [home / "Library" / "Application Support" / "Firefox" / "Profiles"]
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        return [Path(appdata) / "Mozilla" / "Firefox" / "Profiles"] if appdata else []
    return [
        home / ".mozilla" / "firefox",
        home / "snap" / "firefox" / "common" / ".mozilla" / "firefox",
        home / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox",
    ]


def find_session_file(
    *,
    profile: str | None = None,
    profile_roots: Sequence[Path] | None = None,
) -> Path:
    """Locate the most recently updated Firefox session backup file."""
    roots = list(profile_roots) if profile_roots is not None else firefox_profile_dirs()
    exact_matches: list[Path] = []
    candidates: list[Path] = []

    for root in roots:
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            backups_dir = entry / "sessionstore-backups"
            if not backups_dir.is_dir():
                continue
            session_file: Path | None = None
            for backup_name in SESSION_BACKUP_NAMES:
                candidate = backups_dir / backup_name
                if candidate.is_file():
                    session_file = candidate
                    break
            if session_file is None:
                continue

            if profile is None:
                candidates.append(session_file)
            elif entry.name == profile:
                exact_matches.append(session_file)
            elif profile.lower() in entry.name.lower():
                candidates.append(session_file)

    matched = exact_matches or candidates
    if not matched:
        if profile is not None:
            raise SessionFileError(f"No Firefox session backup found for profile matching '{profile}'.")
        raise SessionFileError("No Firefox session backup was found in standard profile locations.")

    return max(matched, key=lambda p: p.stat().st_mtime)


def _escape_md_label(text: str) -> str:
    return text.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def format_tabs(
    tabs: Sequence[TabInfo],
    fmt: str = "txt",
    *,
    include_titles: bool = False,
    group_by_window: bool = False,
) -> str:
    """Format extracted tabs as txt, md, json, or csv."""
    if fmt == "json":
        return json.dumps([asdict(tab) for tab in tabs], indent=2, ensure_ascii=False) + "\n"

    if fmt == "csv":
        buf = io.StringIO(newline="")
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(["window", "title", "url", "pinned", "closed"])
        for tab in tabs:
            writer.writerow([tab.window, tab.title, tab.url, tab.pinned, tab.closed])
        return buf.getvalue()

    if fmt not in ("txt", "md"):
        raise ValueError(f"Unsupported output format: {fmt}")

    lines: list[str] = []
    current_window: int | None = None
    for tab in tabs:
        if group_by_window and tab.window != current_window:
            if lines:
                lines.append("")
            heading = f"## Window {tab.window}" if fmt == "md" else f"# Window {tab.window}"
            lines.append(heading)
            current_window = tab.window

        if fmt == "md":
            label = _escape_md_label(tab.title) if tab.title else tab.url
            lines.append(f"- [{label}]({tab.url})")
        elif include_titles and tab.title:
            lines.append(f"{tab.title}\t{tab.url}")
        else:
            lines.append(tab.url)

    return "\n".join(lines) + "\n"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Read a Firefox .jsonlz4 session backup, print the current URL of "
            "each saved tab, and write the URLs to a UTF-8 file."
        ),
        epilog=(
            "The source session file is read only. By default, output is "
            "<session-file-name>-urls.<format> in the current directory. "
            "Use '-o -' to write only to stdout."
        ),
    )
    parser.add_argument(
        "session_file",
        nargs="?",
        type=Path,
        help="Firefox .jsonlz4 backup to read (omit when using --auto or --profile)",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="auto-locate the most recently updated Firefox session backup",
    )
    parser.add_argument(
        "--profile",
        type=str,
        help="auto-locate the session backup for a Firefox profile matching this name",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        help="output file to create, or '-' for stdout only (default: <session-file-name>-urls.<format>)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="overwrite the output file if it already exists",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="suppress printing extracted output to stdout when writing to a file",
    )
    parser.add_argument(
        "--format",
        choices=OUTPUT_FORMATS,
        default="txt",
        help="output format (default: txt)",
    )
    parser.add_argument(
        "--unique",
        action="store_true",
        help="deduplicate URLs while preserving order",
    )
    parser.add_argument(
        "--exclude-internal",
        action="store_true",
        help="skip internal Firefox URLs (about:, moz-extension:, chrome:, resource:)",
    )
    parser.add_argument(
        "--include-closed",
        action="store_true",
        help="include recently closed tabs and closed windows",
    )
    parser.add_argument(
        "--include-titles",
        action="store_true",
        help="include tab titles in txt output (<title>\\t<url>)",
    )
    parser.add_argument(
        "--group-by-window",
        action="store_true",
        help="group txt or md output by window",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        if args.session_file is not None and (args.auto or args.profile is not None):
            raise SessionFileError("Cannot combine session_file with --auto or --profile.")
        if args.session_file is None and not args.auto and args.profile is None:
            raise SessionFileError("Provide a session_file path, or use --auto / --profile.")

        stdout_only = args.output == "-"
        if stdout_only and args.quiet:
            raise SessionFileError("Cannot combine --quiet with --output -.")

        if args.session_file is not None:
            source = args.session_file.expanduser()
        else:
            source = find_session_file(profile=args.profile)

        output: Path | None = None
        if not stdout_only:
            output = (
                Path(args.output).expanduser()
                if args.output is not None
                else Path.cwd() / f"{source.name}-urls.{args.format}"
            )

        if not source.is_file():
            raise SessionFileError(f"Input file not found: {source}")
        if output is not None:
            if source.resolve() == output.resolve():
                raise SessionFileError("Output path resolves to the source file; refusing to overwrite it.")
            if output.exists() and not args.force:
                raise SessionFileError(
                    f"Output already exists: {output}\nChoose another --output path or use --force to overwrite it."
                )

        raw_data = source.read_bytes()
        json_bytes = decompress_mozlz4(raw_data)
        try:
            session = json.loads(json_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SessionFileError(f"Could not parse the decompressed session JSON: {exc}") from exc

        tabs = extract_tabs(
            session,
            include_closed=args.include_closed,
            exclude_internal=args.exclude_internal,
            unique=args.unique,
        )
        if not tabs:
            raise SessionFileError("No tab URLs were found in the saved session.")

        rendered = format_tabs(
            tabs,
            args.format,
            include_titles=args.include_titles,
            group_by_window=args.group_by_window,
        )

        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            mode = "w" if args.force else "x"
            with output.open(mode, encoding="utf-8", newline="\n") as handle:
                handle.write(rendered)

        if not args.quiet:
            sys.stdout.write(rendered)

        if output is not None:
            prefix = "\n" if not args.quiet else ""
            print(f"{prefix}Found {len(tabs)} tab URL(s). Saved to: {output}", file=sys.stderr)
        return 0
    except (OSError, SessionFileError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
