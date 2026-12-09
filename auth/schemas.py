from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$"
    ),
]
NewPassword = Annotated[SecretStr, Field(min_length=8, max_length=128)]
Password = Annotated[SecretStr, Field(min_length=1, max_length=128)]


class AuthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterInput(AuthInput):
    login: Name
    first_name: Name
    last_name: Name
    password: NewPassword


class LoginInput(AuthInput):
    login: Name
    password: Password


class RefreshInput(AuthInput):
    refresh_token: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class ChangePasswordInput(AuthInput):
    current_password: Password
    new_password: NewPassword


class UserProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    login: str
    first_name: str
    last_name: str
    role: Literal["student", "admin"]


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
