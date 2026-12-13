"""Keep keyword-only call boundaries strict when using PEP 692 input types."""

from collections.abc import Mapping


def validate_keywords(schema: type, values: Mapping[str, object]) -> None:
    """Unpack checks callers statically. Reject missing and unknown names at runtime too."""
    missing = schema.__required_keys__ - values.keys()
    unexpected = values.keys() - schema.__required_keys__ - schema.__optional_keys__
    if missing:
        raise TypeError(f"Missing required arguments for {schema.__name__}: {sorted(missing)}")
    if unexpected:
        raise TypeError(f"Unexpected arguments for {schema.__name__}: {sorted(unexpected)}")
