"""Extract tab URLs from Firefox .jsonlz4 session backups."""

from firefox_session_urls.core import (
    SessionFileError,
    TabInfo,
    decompress_mozlz4,
    extract_tab_urls,
    extract_tabs,
    find_session_file,
    format_tabs,
    main,
)

__all__ = [
    "SessionFileError",
    "TabInfo",
    "decompress_mozlz4",
    "extract_tab_urls",
    "extract_tabs",
    "find_session_file",
    "format_tabs",
    "main",
]
__version__ = "0.1.0"
