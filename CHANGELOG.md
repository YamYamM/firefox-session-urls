# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Multiple output formats via `--format` (`txt`, `md`, `json`, `csv`), `--include-titles`, and `--group-by-window`.
- Filtering flags: `--unique`, `--exclude-internal`, and `--include-closed` (`_closedTabs` and `_closedWindows`).
- Automatic Firefox profile discovery with `--auto` and `--profile`.
- Pipeline-friendly `-o -` (stdout only) and `-q` / `--quiet` modes.
- Public Python API helpers: `TabInfo`, `extract_tabs`, `format_tabs`, and `find_session_file`.
- GitHub Actions CI workflow covering Python 3.10–3.13.

### Changed
- Optimized non-overlapping LZ4 match copying in `decompress_mozlz4` using slice extension.
- Expanded unit and CLI test suite to 35 tests.

## [0.1.0] - 2026-12-12

### Added
- Initial release with pure-Python `mozLz4` decompression and tab URL extraction CLI.
