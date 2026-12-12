import csv
import io
import json
import os
import struct
from pathlib import Path

import pytest

from firefox_session_urls import (
    SessionFileError,
    TabInfo,
    decompress_mozlz4,
    extract_tab_urls,
    extract_tabs,
    find_session_file,
    format_tabs,
    main,
)
from firefox_session_urls import core as core_mod


def _encode_length_extra(length: int) -> bytes:
    """Encode LZ4 extended length bytes for a value >= 15."""
    rest = length - 15
    return b"\xff" * (rest // 255) + bytes([rest % 255])


def make_mozlz4(payload: bytes) -> bytes:
    """Build a mozLz4 file using a single literal-only LZ4 sequence."""
    n = len(payload)
    if n < 15:
        block = bytes([n << 4]) + payload
    else:
        block = bytes([0xF0]) + _encode_length_extra(n) + payload
    return b"mozLz40\0" + struct.pack("<I", n) + block


def wrap_mozlz4(raw_lz4_block: bytes, uncompressed_size: int) -> bytes:
    return b"mozLz40\0" + struct.pack("<I", uncompressed_size) + raw_lz4_block


SESSION = {
    "windows": [
        {
            "tabs": [
                {
                    "index": 2,
                    "pinned": True,
                    "entries": [
                        {"url": "https://a", "title": "Page A"},
                        {"url": "https://b", "title": "Page B"},
                    ],
                },
                {"entries": [{"url": "about:preferences", "title": "Settings"}]},
            ],
            "_closedTabs": [
                {
                    "state": {
                        "index": 1,
                        "entries": [{"url": "https://closed-tab", "title": "Closed Tab"}],
                    }
                }
            ],
        },
        {
            "tabs": [
                {"entries": [{"url": "https://c", "title": "Page [C]"}]},
                {"entries": [{"url": "https://b", "title": "Duplicate B"}]},
                {"entries": []},
            ]
        },
    ],
    "_closedWindows": [
        {
            "tabs": [
                {"entries": [{"url": "https://closed-win", "title": "Closed Window Tab"}]},
            ]
        }
    ],
}


# --- LZ4 decompression tests ---


def test_roundtrip_literal_only():
    data = json.dumps(SESSION).encode()
    assert decompress_mozlz4(make_mozlz4(data)) == data


def test_decompress_short_literal():
    assert decompress_mozlz4(make_mozlz4(b"hello")) == b"hello"


def test_decompress_extended_literal_over_270():
    payload = bytes(range(256)) * 2  # 512 bytes (> 15 + 255)
    assert decompress_mozlz4(make_mozlz4(payload)) == payload


def test_decompress_non_overlapping_match():
    # Literals: "abcd1234" (len 8), match: offset 8, length 4 ("abcd"), trailing literal "!" (len 1)
    # Token 1: literal=8, match_nibble=0 (match_len=4) -> 0x80
    # Offset: 8 -> b"\x08\x00"
    # Token 2: literal=1, match_nibble=0 -> 0x10, literal b"!"
    block = bytes([0x80]) + b"abcd1234" + struct.pack("<H", 8) + bytes([0x10]) + b"!"
    expected = b"abcd1234abcd!"
    assert decompress_mozlz4(wrap_mozlz4(block, len(expected))) == expected


def test_decompress_overlapping_rle_match():
    # Literal "a" (len 1), match offset 1, length 29 (token nibble 15 + extra 10 -> 15+4+10 = 29)
    # Followed by trailing literal "Z" (len 1)
    block = bytes([0x1F]) + b"a" + struct.pack("<H", 1) + bytes([10]) + bytes([0x10]) + b"Z"
    expected = b"a" * 30 + b"Z"
    assert decompress_mozlz4(wrap_mozlz4(block, len(expected))) == expected


def test_decompress_overlapping_pattern_match():
    # Literal "abc" (len 3), match offset 3, length 10 (nibble 6 -> 6+4=10) -> "abc" + "abcabcabca"
    block = bytes([0x36]) + b"abc" + struct.pack("<H", 3) + bytes([0x00])
    expected = b"abcabcabcabca"
    assert decompress_mozlz4(wrap_mozlz4(block, len(expected))) == expected


def test_decompress_extended_match_length_over_274():
    # Literal "x" (len 1), match offset 1, length 300 (nibble 15 -> 19 + 281 -> extra: 255, 26)
    block = bytes([0x1F]) + b"x" + struct.pack("<H", 1) + bytes([255, 26]) + bytes([0x00])
    expected = b"x" * 301
    assert decompress_mozlz4(wrap_mozlz4(block, len(expected))) == expected


@pytest.mark.parametrize(
    ("data", "match"),
    [
        (b"short", "too short"),
        (b"x" * 20, "Missing mozLz4 header"),
        (b"mozLz40\0" + struct.pack("<I", core_mod.MAX_UNCOMPRESSED_SIZE + 1), "safety limit"),
        (wrap_mozlz4(bytes([0xF0]), 20), "Truncated LZ4 literal length"),
        (wrap_mozlz4(bytes([0x50]) + b"ab", 5), "extends past the end"),
        (wrap_mozlz4(bytes([0x50]) + b"abcde", 4), "exceeds the declared uncompressed size"),
        (wrap_mozlz4(bytes([0x10]) + b"a" + b"\x01", 5), "Truncated LZ4 match offset"),
        (wrap_mozlz4(bytes([0x10]) + b"a" + struct.pack("<H", 0), 5), "Invalid LZ4 match offset"),
        (wrap_mozlz4(bytes([0x10]) + b"a" + struct.pack("<H", 5), 5), "Invalid LZ4 match offset"),
        (wrap_mozlz4(bytes([0x1F]) + b"a" + struct.pack("<H", 1), 25), "Truncated LZ4 match length"),
        (wrap_mozlz4(bytes([0x10]) + b"a" + struct.pack("<H", 1), 3), "exceeds the declared uncompressed size"),
        (wrap_mozlz4(bytes([0x20]) + b"ab", 5), "Decompressed size mismatch"),
    ],
)
def test_decompress_errors(data: bytes, match: str):
    with pytest.raises(SessionFileError, match=match):
        decompress_mozlz4(data)


# --- Tab & URL extraction tests ---


def test_extract_tab_urls_default():
    assert extract_tab_urls(SESSION) == [
        "https://b",
        "about:preferences",
        "https://c",
        "https://b",
    ]


def test_extract_tabs_filtering_and_closed():
    tabs = extract_tabs(SESSION, include_closed=True, exclude_internal=True, unique=True)
    assert [(t.url, t.window, t.pinned, t.closed) for t in tabs] == [
        ("https://b", 1, True, False),
        ("https://closed-tab", 1, False, True),
        ("https://c", 2, False, False),
        ("https://closed-win", 3, False, True),
    ]


def test_extract_tabs_index_edge_cases():
    session = {
        "windows": [
            {
                "tabs": [
                    {"index": True, "entries": [{"url": "https://first"}, {"url": "https://last"}]},
                    {"index": 99, "entries": [{"url": "https://first2"}, {"url": "https://last2"}]},
                    {"index": 0, "entries": [{"url": "https://first3"}, {"url": "https://last3"}]},
                    "not-a-dict",
                    {"entries": ["not-a-dict"]},
                    {"entries": [{"url": ""}]},
                ]
            },
            "not-a-window",
            {"tabs": "not-a-list"},
        ]
    }
    assert extract_tab_urls(session) == ["https://last", "https://last2", "https://last3"]


def test_extract_tabs_invalid_session():
    with pytest.raises(SessionFileError, match="not a JSON object"):
        extract_tabs([])
    with pytest.raises(SessionFileError, match="No Firefox windows list"):
        extract_tabs({"windows": "nope"})


# --- Formatting tests ---


def test_format_tabs_txt():
    tabs = [
        TabInfo(url="https://a", title="Alpha", window=1),
        TabInfo(url="https://b", title="", window=2),
    ]
    assert format_tabs(tabs, "txt") == "https://a\nhttps://b\n"
    assert format_tabs(tabs, "txt", include_titles=True) == "Alpha\thttps://a\nhttps://b\n"
    assert format_tabs(tabs, "txt", group_by_window=True) == "# Window 1\nhttps://a\n\n# Window 2\nhttps://b\n"


def test_format_tabs_md():
    tabs = [
        TabInfo(url="https://a", title="Page [1]", window=1),
        TabInfo(url="https://b", title="", window=2),
    ]
    rendered = format_tabs(tabs, "md", group_by_window=True)
    assert rendered == "## Window 1\n- [Page \\[1\\]](https://a)\n\n## Window 2\n- [https://b](https://b)\n"


def test_format_tabs_json():
    tabs = [TabInfo(url="https://a", title="Alpha", window=1, pinned=True, closed=False)]
    parsed = json.loads(format_tabs(tabs, "json"))
    assert parsed == [{"url": "https://a", "title": "Alpha", "window": 1, "pinned": True, "closed": False}]


def test_format_tabs_csv():
    tabs = [TabInfo(url="https://a", title="Alpha, Beta", window=1, pinned=False, closed=True)]
    rows = list(csv.reader(io.StringIO(format_tabs(tabs, "csv"))))
    assert rows == [
        ["window", "title", "url", "pinned", "closed"],
        ["1", "Alpha, Beta", "https://a", "False", "True"],
    ]


def test_format_tabs_invalid():
    with pytest.raises(ValueError, match="Unsupported output format"):
        format_tabs([], "xml")


# --- Profile auto-discovery tests ---


def test_find_session_file_auto_and_profile(tmp_path: Path):
    p1 = tmp_path / "abc.default-release" / "sessionstore-backups"
    p2 = tmp_path / "xyz.work" / "sessionstore-backups"
    p1.mkdir(parents=True)
    p2.mkdir(parents=True)

    f1 = p1 / "recovery.jsonlz4"
    f2 = p2 / "previous.jsonlz4"
    f1.write_bytes(b"old")
    f2.write_bytes(b"new")
    os.utime(f1, (1000, 1000))
    os.utime(f2, (2000, 2000))

    assert find_session_file(profile_roots=[tmp_path]) == f2
    assert find_session_file(profile="default-release", profile_roots=[tmp_path]) == f1
    assert find_session_file(profile="xyz.work", profile_roots=[tmp_path]) == f2

    with pytest.raises(SessionFileError, match="matching 'missing'"):
        find_session_file(profile="missing", profile_roots=[tmp_path])


def test_find_session_file_none_found(tmp_path: Path):
    with pytest.raises(SessionFileError, match="No Firefox session backup"):
        find_session_file(profile_roots=[tmp_path])


# --- CLI tests ---


def test_main_writes_output_and_force(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    src = tmp_path / "s.jsonlz4"
    src.write_bytes(make_mozlz4(json.dumps(SESSION).encode()))
    out = tmp_path / "out.txt"

    assert main([str(src), "-o", str(out), "--unique", "--exclude-internal"]) == 0
    assert out.read_text() == "https://b\nhttps://c\n"
    captured = capsys.readouterr()
    assert captured.out == "https://b\nhttps://c\n"
    assert "Found 2 tab URL(s)." in captured.err

    # Refuses to overwrite without --force
    assert main([str(src), "-o", str(out)]) == 1
    assert "already exists" in capsys.readouterr().err

    # Overwrites with --force and --quiet
    assert main([str(src), "-o", str(out), "--force", "--quiet", "--format", "json"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Saved to:" in captured.err
    assert len(json.loads(out.read_text())) == 4


def test_main_stdout_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    src = tmp_path / "s.jsonlz4"
    src.write_bytes(make_mozlz4(json.dumps(SESSION).encode()))

    assert main([str(src), "-o", "-", "--unique", "--exclude-internal"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "https://b\nhttps://c\n"
    assert captured.err == ""


def test_main_default_output_in_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "recovery.jsonlz4"
    src.write_bytes(make_mozlz4(json.dumps(SESSION).encode()))

    assert main([str(src), "--format", "md", "--unique", "--exclude-internal"]) == 0
    out = tmp_path / "recovery.jsonlz4-urls.md"
    assert out.is_file()
    assert "- [Page B](https://b)\n" in out.read_text()


def test_main_auto_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    prof = tmp_path / "abc.default" / "sessionstore-backups"
    prof.mkdir(parents=True)
    src = prof / "recovery.jsonlz4"
    src.write_bytes(make_mozlz4(json.dumps(SESSION).encode()))
    monkeypatch.setattr(core_mod, "firefox_profile_dirs", lambda: [tmp_path])

    assert main(["--auto", "-o", "-", "--unique", "--exclude-internal"]) == 0
    assert capsys.readouterr().out == "https://b\nhttps://c\n"


def test_main_error_cases(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    src = tmp_path / "s.jsonlz4"
    src.write_bytes(make_mozlz4(json.dumps(SESSION).encode()))

    # Missing source argument
    assert main([]) == 1
    assert "Provide a session_file" in capsys.readouterr().err

    # Combining source and --auto
    assert main([str(src), "--auto"]) == 1
    assert "Cannot combine" in capsys.readouterr().err

    # Combining --quiet and -o -
    assert main([str(src), "-o", "-", "--quiet"]) == 1
    assert "Cannot combine --quiet" in capsys.readouterr().err

    # Missing input file
    assert main([str(tmp_path / "nope.jsonlz4"), "-o", "-"]) == 1
    assert "Input file not found" in capsys.readouterr().err

    # Source equals output
    assert main([str(src), "-o", str(src), "--force"]) == 1
    assert "resolves to the source file" in capsys.readouterr().err

    # Corrupt JSON
    bad_json = tmp_path / "bad.jsonlz4"
    bad_json.write_bytes(make_mozlz4(b"{not valid json"))
    assert main([str(bad_json), "-o", "-"]) == 1
    assert "Could not parse" in capsys.readouterr().err

    # Empty session
    empty = tmp_path / "empty.jsonlz4"
    empty.write_bytes(make_mozlz4(json.dumps({"windows": []}).encode()))
    assert main([str(empty), "-o", "-"]) == 1
    assert "No tab URLs" in capsys.readouterr().err
