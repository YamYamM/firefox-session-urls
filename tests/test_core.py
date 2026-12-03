import json
import struct

import pytest

from firefox_session_urls import SessionFileError, decompress_mozlz4, extract_tab_urls, main


def make_mozlz4(payload: bytes) -> bytes:
    """Build a mozLz4 file using a single literal-only LZ4 sequence."""
    n = len(payload)
    if n < 15:
        block = bytes([n << 4]) + payload
    else:
        rest = n - 15
        ext = b"\xff" * (rest // 255) + bytes([rest % 255])
        block = bytes([0xF0]) + ext + payload
    return b"mozLz40\0" + struct.pack("<I", n) + block


SESSION = {
    "windows": [
        {"tabs": [{"index": 2, "entries": [{"url": "https://a"}, {"url": "https://b"}]}]},
        {"tabs": [{"entries": [{"url": "https://c"}]}, {"entries": []}]},
    ]
}


def test_roundtrip():
    data = json.dumps(SESSION).encode()
    assert decompress_mozlz4(make_mozlz4(data)) == data


def test_extract_urls():
    assert extract_tab_urls(SESSION) == ["https://b", "https://c"]


def test_bad_header():
    with pytest.raises(SessionFileError):
        decompress_mozlz4(b"x" * 20)


def test_main_writes_output(tmp_path, capsys):
    src = tmp_path / "s.jsonlz4"
    src.write_bytes(make_mozlz4(json.dumps(SESSION).encode()))
    out = tmp_path / "out.txt"
    assert main([str(src), "-o", str(out)]) == 0
    assert out.read_text() == "https://b\nhttps://c\n"
    assert main([str(src), "-o", str(out)]) == 1  # refuses to overwrite
