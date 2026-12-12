# Style guide

Ruff and ty enforce what they can: run `uv run ruff check .`, `uv run ruff format .` and `uv run ty check src`. Their settings are in `pyproject.toml`. This guide covers the rest.

## Python

- **Layout:** 120-character lines and single quotes, with double quotes for docstrings. Ruff handles both.
- **Types:** annotate every function, apart from test arguments. Use current syntax: `str | None`, `list[int]`, `type Name = ...`, `Self`.
- **Function names are verbs:** `find_token`, `list_reviews`. Functions that return a yes or no can start with `is_` or `has_`.
- **Fields, attributes and properties are nouns:** `base_url`, `page_size`. Classes can be either.
- **Modern Python where it reads better:** `match` for choosing by type or shape, `:=` to avoid a repeated call or lookup, `pathlib` over `os.path`, comprehensions over loops that only build a list.
- **Data from outside goes through a Pydantic model** before other code uses it.
- **Errors:** raise one of the package's own exceptions, with a message that says what to do next. Put the message in a `msg` variable first. Catch specific exceptions, not `Exception`.
- **Silencing a check:** use `# noqa: RULE` or `# ty: ignore[rule]` on the one line where the tool is wrong, never for a whole file. Add the reason if it isn't obvious.

### Regions

A module with several groups of related code, such as constants, exceptions, helpers and a class, wraps each group in a pair of markers. A module with one group needs none.

```python
# region Exceptions
class PretalxError(RuntimeError):
    """Base for this client's errors."""


# endregion
```

### Docstrings

Every module, class and top-level function or method has a Google-style docstring. Its first line says what the thing does, in terms its name doesn't already give. Don't repeat types, since the annotations have them.

- **`Args:`** when there's more than one argument, or one whose use isn't obvious. Say what the input is.
- **`Returns:`** or **`Yields:`** when something is returned, saying what it means. A small helper can skip it if its first line already says so.
- **`Raises:`** with one entry for each `raise`, saying when it happens. Two `raise ScoreError` lines get two entries.
- **`Notes:`** only for a quirk that callers need to know.
- **`Examples:`** only if they help, written as `>>>` sessions.

Functions that fill in another library's interface, such as pytest hooks, don't need the sections. Nested functions don't need a docstring at all.

```python
def delete_event(base_url: str) -> bool:
    """Forget the event to use on a server.

    Args:
        base_url: The server's address.

    Returns:
        Whether there was one to forget.
    """
```

### Comments

Assume a comment shouldn't be there. Keep it only if it's accurate and does one of these:

- explains something the code doesn't show, such as a unit or a data format
- gives the reason the code is written this way, such as a pretalx quirk or why the obvious approach fails
- points to a document in this repo

Don't cite issues or pull requests (`#123`), or describe what the code used to do. State the reason itself.

```python
# Good: the reason isn't visible in the code.
# pretalx rejects an empty list even for events where scores are optional.
if score_ids := list(scores):

# Bad: repeats the code.
# Check if there are scores.
```

## Tests

`CONTRIBUTING.md` explains the fixtures, recordings and live tests. In the code:

- Test files are `tests/<module>_test.py`. Tests are functions, not classes.
- Name a test after the behavior it checks: `test_unknown_event_is_not_saved`. Its docstring starts with "Test that".
- Mark the sections with `# Arrange`, `# Act` and `# Assert`. Leave out an empty one, and use `# Act and Assert` when they're a single step.
- Check results a user would see, such as output, saved files and requests the fake server received, not which functions were called.
- Don't use `unittest.mock`. Test real code against a working stand-in, such as `FakePretalx`. Monkeypatching is fine for pointing code at a stand-in or setting the environment.
- Warnings fail the tests. Fix the cause instead of ignoring them.

## Command line

- Messages say what happened or what to do next, in plain language: `no event chosen: run "pretalx use-event SLUG", or use --event`.
- Use logging for all output, never `print`. `LOG.info` in `pretalx.cli` is for results, and goes to stdout. Every other level and logger goes to stderr, so results can be piped.
- Log a table or JSON document as one message, so it stays in one piece in a log file.
- `SafeFormatter` removes control characters that submitters could use against a terminal. Give it to any new log handler.
- Secrets never go in options, output or logs.

## Markdown and other files

- Don't hard-wrap Markdown. Put each paragraph or list item on one line, however long. The same goes for issues and pull requests.
- Write in plain language with short sentences, and use sentence case for headings.
- Keep each fact in one document and link to it from others.
- Scripts with any logic are Python. Don't embed one language in another: a workflow step runs one command or a short pipeline, and anything longer goes in its own file.

## Commits

- Make each commit one logical change that passes the checks.
- Write the subject as an instruction, in sentence case with no period: `Add a contributing guide`.
- Use the body to say why, when the subject doesn't make it obvious.
