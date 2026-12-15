"""Tests for the version that the package and the Claude Code plugin share."""

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_plugin_version_matches_project():
    """Test that the plugin has the project's version, as `scripts/version.py bump` sets it."""
    # Arrange
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text())['project']['version']

    # Act
    plugin = json.loads((ROOT / '.claude-plugin' / 'plugin.json').read_text())['version']

    # Assert
    assert plugin == project
