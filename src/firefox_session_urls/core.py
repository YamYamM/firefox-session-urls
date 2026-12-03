"""Extract the current URL from each tab in a Firefox .jsonlz4 session backup.

The input file is opened read-only. By default, URLs are written to
<session-file-name>-urls.txt in the current directory. Existing output files
are never overwritten unless --force is supplied.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

MAGIC = b"mozLz40\0"
HEADER_SIZE = 12  # 8-byte magic plus 4-byte uncompressed size (little-endian)
MAX_UNCOMPRESSED_SIZE = 512 * 1024 * 1024


class SessionFileError(Exception):
    """Raised when a Firefox session file is malformed or unsupported."""


def decompress_mozlz4(data: bytes) -> bytes:
    """Decompress Mozilla's mozLz4 wrapper containing a raw LZ4 block."""
    if len(data) < HEADER_SIZE:
        raise SessionFileError("File is too short to be a Firefox mozLz4 file.")
    if data[:8] != MAGIC:
        raise SessionFileError(
            "Missing mozLz4 header. Choose a Firefox .jsonlz4 session backup."
        )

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

        # Copy one byte at a time because LZ4 matches may overlap their source.
        for _ in range(match_length):
            output.append(output[-offset])

    if len(output) != expected_size:
        raise SessionFileError(
            f"Decompressed size mismatch: expected {expected_size:,} bytes, "
            f"got {len(output):,}. The file may be incomplete or damaged."
        )
    return bytes(output)


def current_tab_url(tab: Any) -> str | None:
    """Return a tab's selected history entry URL, if present."""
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
    return url if isinstance(url, str) and url else None


def extract_tab_urls(session: Any) -> list[str]:
    """Collect one selected URL per tab, in window/tab order."""
    if not isinstance(session, dict):
        raise SessionFileError("The decompressed session data is not a JSON object.")
    windows = session.get("windows")
    if not isinstance(windows, list):
        raise SessionFileError("No Firefox windows list was found in the session data.")

    urls: list[str] = []
    for window in windows:
        if not isinstance(window, dict):
            continue
        tabs = window.get("tabs")
        if not isinstance(tabs, list):
            continue
        for tab in tabs:
            url = current_tab_url(tab)
            if url is not None:
                urls.append(url)
    return urls


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Read a Firefox .jsonlz4 session backup, print the current URL of "
            "each saved tab, and write the URLs to a UTF-8 text file."
        ),
        epilog=(
            "The source session file is read only. By default, output is "
            "<session-file-name>-urls.txt in the current directory."
        ),
    )
    parser.add_argument("session_file", type=Path, help="Firefox .jsonlz4 backup to read")
    parser.add_argument(
        "-o", "--output", type=Path,
        help="text file to create (default: <session-file-name>-urls.txt in current directory)",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="overwrite the output file if it already exists",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    source = args.session_file.expanduser()
    output = args.output.expanduser() if args.output else Path.cwd() / f"{source.name}-urls.txt"

    try:
        if not source.is_file():
            raise SessionFileError(f"Input file not found: {source}")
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

        urls = extract_tab_urls(session)
        if not urls:
            raise SessionFileError("No tab URLs were found in the saved session.")

        output.parent.mkdir(parents=True, exist_ok=True)
        mode = "w" if args.force else "x"
        with output.open(mode, encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(urls) + "\n")

        for url in urls:
            print(url)
        print(f"\nFound {len(urls)} tab URL(s). Saved to: {output}", file=sys.stderr)
        return 0
    except (OSError, SessionFileError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
