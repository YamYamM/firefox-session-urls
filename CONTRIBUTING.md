# Contributing

Contributions are welcome!

## Development Setup

```sh
git clone https://github.com/YamYamM/firefox-session-urls.git
cd firefox-session-urls
make venv
```

## Guidelines

- Keep runtime dependencies at **zero** (Python standard library only, Python 3.10+).
- Maintain strict type annotations (`mypy` runs with `strict = true`).
- Add or update tests in `tests/` for any new behavior or bug fix.
- Run the full check suite before opening a pull request:

```sh
make test
make lint
```
