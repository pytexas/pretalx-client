"""Tests for reading settings."""

import os

import pytest

from pretalx.config import load_settings

pytestmark = pytest.mark.usefixtures('no_settings')


def test_reads_env_file_of_a_parent_directory(tmp_path, monkeypatch):
    """Test that a `.env` file is found from a subdirectory, without changing the environment."""
    # Arrange
    (tmp_path / '.env').write_text('PRETALX_TOKEN=from-file\nOTHER_SECRET=x\nPRETALX_EVENT=\n')
    (tmp_path / 'sub').mkdir()
    monkeypatch.chdir(tmp_path / 'sub')

    # Act
    settings = load_settings()

    # Assert
    assert settings == {'PRETALX_TOKEN': 'from-file'}
    assert 'PRETALX_TOKEN' not in os.environ


def test_environment_wins_over_env_file(tmp_path, monkeypatch):
    """Test that an environment variable overrides the file."""
    # Arrange
    (tmp_path / '.env').write_text('PRETALX_EVENT=from-file\n')
    monkeypatch.setenv('PRETALX_EVENT', 'from-environment')

    # Act and Assert
    assert load_settings() == {'PRETALX_EVENT': 'from-environment'}
