"""Extract tab URLs from Firefox .jsonlz4 session backups."""

from firefox_session_urls.core import (
    SessionFileError,
    decompress_mozlz4,
    extract_tab_urls,
    main,
)

__all__ = ["SessionFileError", "decompress_mozlz4", "extract_tab_urls", "main"]
__version__ = "0.1.0"
