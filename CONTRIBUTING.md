# Contributing

Thanks for considering a contribution to `sqlite-feature-flags`.

## Development

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

## Guidelines

- Keep the dependency footprint minimal.
- Preserve stable JSON output in the CLI.
- Add or update tests for behavior changes.
- Prefer backward-compatible schema evolution when possible.
- Document public API or CLI changes in `README.md` and `CHANGELOG.md`.

## Pull Request Checklist

- Tests pass locally.
- Public behavior is documented.
- New flags logic includes unit coverage.
- No generated caches or local database files are committed.

