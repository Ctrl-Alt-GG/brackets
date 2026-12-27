from __future__ import annotations

from typing import Annotated

from pydantic import EmailStr, Field, StringConstraints, field_validator, model_validator

from bracket.models.db.shared import ApiModel, BaseModelORM, RequestModel
from bracket.utils.id_types import UserId
from bracket.utils.pydantic import Name
from bracket.utils.security import (
    PASSWORD_INPUT_MAX_LENGTH,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    normalize_email,
    validate_password_strength,
)
from bracket.utils.types import UtcDatetime


class UserBase(BaseModelORM):
    email: EmailStr
    name: str
    created: UtcDatetime

    @field_validator("email")
    @classmethod
    def normalize_user_email(cls, value: str) -> str:
        return normalize_email(value)


class UserInsertable(UserBase):
    password_hash: str | None = None


class User(UserBase):
    id: UserId
    password_hash: str | None = None


class UserPublic(UserBase):
    id: UserId


class UserToUpdate(RequestModel):
    email: EmailStr
    name: Name
    # Only needed to change the email, which is what the account signs in with.
    current_password: str | None = Field(default=None, max_length=PASSWORD_INPUT_MAX_LENGTH)

    @field_validator("email")
    @classmethod
    def normalize_updated_email(cls, value: str) -> str:
        return normalize_email(value)


class UserPasswordToUpdate(RequestModel):
    current_password: Annotated[str, StringConstraints(max_length=PASSWORD_INPUT_MAX_LENGTH)]
    # The strength is checked by the route, which knows the user's details a password mustn't use.
    password: Annotated[
        str, StringConstraints(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
    ]


class UserToRegister(RequestModel):
    email: EmailStr
    name: Name
    password: str

    @field_validator("email")
    @classmethod
    def normalize_registration_email(cls, value: str) -> str:
        return normalize_email(value)

    @model_validator(mode="after")
    def validate_registration_password(self) -> UserToRegister:
        self.password = validate_password_strength(self.password, (self.email, self.name))
        return self


class UserInDB(UserBase):
    id: UserId
    password_hash: str


class Token(ApiModel):
    """A signed-in session."""

    # Empty for the frontend, whose session is the cookie that scripts can't read.
    access_token: str
    token_type: str
    user_id: UserId
    name: str
