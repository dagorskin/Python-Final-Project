from typing import Annotated

from pydantic import BeforeValidator, Field


def validate_decimal_id(value: object) -> object:
    # Path parameters arrive as strings. Reject "1.0" and "1_0" before
    # Pydantic can coerce them to valid IDs. Leave JSON types unchanged.
    if isinstance(value, str) and not (value.isascii() and value.isdecimal()):
        raise ValueError("ID must contain only decimal digits")
    return value


EntityId = Annotated[
    int, Field(ge=1, le=2_147_483_647), BeforeValidator(validate_decimal_id)
]
