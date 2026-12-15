"""Bump the project's version, or check that a pull request bumped it.

The version lives in `pyproject.toml`, and `uv.lock` and `.claude-plugin/plugin.json` repeat it. Usage:

    uv run python scripts/version.py bump minor|patch|major
    uv run python scripts/version.py check REF...
"""

import argparse
import json
import logging
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from packaging.version import Version

LOG = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / 'pyproject.toml'
PLUGIN = ROOT / '.claude-plugin' / 'plugin.json'
# Matches the version field and keeps the rest of the file's hand formatting.
PLUGIN_VERSION = re.compile(r'("version":\s*")[^"]*(")')


def read_version(ref: str | None = None) -> Version:
    """Read the project version from `pyproject.toml`.

    Args:
        ref: The git ref to read it at, or None for the working tree.

    Returns:
        The version.
    """
    if ref is None:
        text = PYPROJECT.read_text()
    else:
        # The ref comes from the workflow or the person running this, not from outside.
        text = subprocess.run(  # noqa: S603
            ['git', 'show', f'{ref}:pyproject.toml'],  # noqa: S607  # git is found on the PATH on purpose.
            check=True,
            capture_output=True,
            text=True,
            cwd=ROOT,
        ).stdout
    return Version(tomllib.loads(text)['project']['version'])


def read_plugin_version() -> str:
    """Read the plugin's version from `plugin.json`.

    Returns:
        The version, or an empty string if the file doesn't set one.
    """
    return json.loads(PLUGIN.read_text()).get('version', '')


def bump(part: str) -> int:
    """Bump the version with uv, and copy it into `plugin.json`.

    Args:
        part: Which part of the version to bump: major, minor or patch.

    Returns:
        The exit status.
    """
    subprocess.run(['uv', 'version', '--bump', part], check=True, cwd=ROOT)  # noqa: S603, S607  # uv is found on the PATH.
    version = str(read_version())
    text, count = PLUGIN_VERSION.subn(rf'\g<1>{version}\g<2>', PLUGIN.read_text(), count=1)
    if count != 1:
        LOG.error('No "version" field in %s: add one, then run this again.', PLUGIN)
        return 1
    PLUGIN.write_text(text)
    LOG.info('Set the plugin version to %s.', version)
    return 0


def check(refs: list[str]) -> int:
    """Check that the version is greater than at each ref, and that the plugin has the same one.

    Args:
        refs: The git refs to compare with, such as the pull request's base branch.

    Returns:
        The exit status: 0 when every check passes, 1 otherwise.
    """
    current = read_version()
    failed = False
    if (plugin := read_plugin_version()) != str(current):
        LOG.error('::error file=.claude-plugin/plugin.json::Plugin version %s should be %s.', plugin, current)
        failed = True
    for ref in dict.fromkeys(refs):
        if current > (other := read_version(ref)):
            LOG.info('ok: %s > %s (%s)', current, other, ref)
        else:
            LOG.error('::error file=pyproject.toml::Version %s must be greater than %s on %s.', current, other, ref)
            failed = True
    if failed:
        LOG.error(
            'Bump it with `uv run python scripts/version.py bump minor` for a feature, or `bump patch` for a fix, '
            'chore or docs change. If another PR merged first, merge main in and bump past it.'
        )
    return 1 if failed else 0


def main() -> int:
    """Run the command given on the command line.

    Returns:
        The exit status.
    """
    logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stdout)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    bump_parser = commands.add_parser('bump', help='Bump the version everywhere it appears.')
    bump_parser.add_argument('part', choices=['major', 'minor', 'patch'])
    check_parser = commands.add_parser('check', help='Check that the version was bumped past each ref.')
    check_parser.add_argument('refs', nargs='*', metavar='REF')
    args = parser.parse_args()
    return bump(args.part) if args.command == 'bump' else check(args.refs)


if __name__ == '__main__':
    sys.exit(main())
