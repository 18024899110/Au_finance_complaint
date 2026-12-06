"""Stable repository-root discovery for tests that read checked-in files."""

from __future__ import annotations

from pathlib import Path


def repository_root(file_path: str) -> Path:
    """Find the project root without coupling a test to its category depth."""
    for directory in Path(file_path).resolve().parents:
        if (directory / "pyproject.toml").is_file() and (directory / "docker-compose.yml").is_file():
            return directory
    raise RuntimeError(f"repository root not found for {file_path}")
