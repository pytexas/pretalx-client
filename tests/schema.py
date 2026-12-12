"""The parts of pretalx's published OpenAPI schema that the client depends on, reduced to what could break it.

The schema covers what recordings can't: the request body for posting a review, and query parameters. It needs no token.
"""

import json
from typing import Any

import requests
import yaml

from .recording import RECORDINGS_DIR

SCHEMA_URL = 'https://docs.pretalx.org/schema.yml'
SCHEMA_PATH = RECORDINGS_DIR / 'schema.json'

OPERATIONS = [
    ('get', '/api/'),
    ('get', '/api/events/'),
    ('get', '/api/events/{event}/'),
    ('get', '/api/events/{event}/submissions/'),
    ('get', '/api/events/{event}/submissions/{code__iexact}/'),
    ('get', '/api/events/{event}/reviews/'),
    ('post', '/api/events/{event}/reviews/'),
]
# Objects that only appear in expanded responses, which the schema doesn't link to the operations.
EXPANDED = ['SubmissionOrga', 'Speaker', 'SubmissionType', 'Track', 'Tag', 'Answer', 'Question', 'Resource']


def _describe(field: dict[str, Any]) -> str:
    """Sum up a field's type in one line, such as `array of integer`."""
    if 'allOf' in field or 'oneOf' in field:
        text = ' or '.join(_describe(f) for f in field.get('allOf', field.get('oneOf', [])))
    elif '$ref' in field:
        text = field['$ref'].rpartition('/')[2]
    elif field.get('type') == 'array':
        text = f'array of {_describe(field["items"])}'
    else:
        text = field.get('type', 'any')
    if 'enum' in field:
        text += f' ({", ".join(map(str, field["enum"]))})'
    return text + (' or null' if field.get('nullable') else '')


def fetch_schema() -> dict[str, dict[str, str]]:
    """Fetch the published schema and reduce it to the operations and objects the client uses.

    Returns:
        For each operation, its parameters' types. For each object, its fields' types.
    """
    response = requests.get(SCHEMA_URL, timeout=60)
    response.raise_for_status()
    schema = yaml.safe_load(response.content)

    reduced = {}
    for method, path in OPERATIONS:
        operation = schema['paths'].get(path, {}).get(method)
        reduced[f'{method.upper()} {path}'] = (
            {p['name']: _describe(p['schema']) for p in operation.get('parameters', [])}
            if operation
            else {'(removed)': ''}
        )

    objects = schema['components']['schemas']
    for name in ['Root', 'EventList', 'Review', 'ReviewScore', 'ReviewWriteRequest', *EXPANDED]:
        fields = objects.get(name, {}).get('properties', {'(removed)': {}})
        required = objects.get(name, {}).get('required', [])
        reduced[name] = {k: _describe(v) + (', required' if k in required else '') for k, v in fields.items()}
    return reduced


def load_schema() -> dict[str, dict[str, str]]:
    """Load the reduced schema saved by the recorder."""
    return json.loads(SCHEMA_PATH.read_text(encoding='utf-8'))


def save_schema(schema: dict[str, dict[str, str]]) -> None:
    """Save a reduced schema."""
    SCHEMA_PATH.write_text(json.dumps(schema, indent=2) + '\n', encoding='utf-8')
