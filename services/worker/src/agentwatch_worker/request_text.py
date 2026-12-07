"""Request-body building blocks shared by the identity routes and the enterprise profile."""

import unicodedata

from pydantic import BaseModel, ConfigDict


def clean_text(value: str) -> str:
    """Refuse unencodable text and control characters (PostgreSQL text rejects NUL)."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("must contain only encodable characters") from None
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError("must not contain control characters")
    return value


class RequestBody(BaseModel):
    """Base for request bodies: unknown fields are refused, never ignored."""

    model_config = ConfigDict(extra="forbid")
