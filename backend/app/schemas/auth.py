"""Pydantic schemas for authentication, user profiles, addresses, and eval tokens."""

from datetime import datetime
import re
from typing import Literal
import uuid

from pydantic import BaseModel, Field, field_validator

from app.services.allergens import normalize_allergens, normalize_diet

DietLiteral = Literal["veg", "jain", "eggetarian", "nonveg"]
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+\.[^@\s.]+(?:\.[^@\s.]+)*$")


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(default="Twiggy User", min_length=1, max_length=120)
    diet: str = Field(default="veg")
    allergens: list[str] = Field(default_factory=list)
    default_budget: int | None = Field(default=None, ge=1)
    default_city: str = Field(default="Bengaluru", min_length=2, max_length=64)

    @field_validator("password")
    @classmethod
    def check_password_bytes(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes.")
        return v

    @field_validator("email")
    @classmethod
    def clean_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not _EMAIL_RE.match(cleaned) or ".." in cleaned:
            raise ValueError("Invalid email address.")
        return cleaned

    @field_validator("diet")
    @classmethod
    def clean_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens(v)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("password")
    @classmethod
    def check_password_bytes(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes.")
        return v

    @field_validator("email")
    @classmethod
    def clean_email(cls, v: str) -> str:
        return v.strip().lower()


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: int | None = Field(default=None, ge=1)
    default_city: str | None = Field(default=None, min_length=2, max_length=64)

    @field_validator("diet")
    @classmethod
    def clean_diet(cls, v: str | None) -> str | None:
        return normalize_diet(v) if v is not None else None

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, v: list[str] | None) -> list[str] | None:
        return normalize_allergens(v) if v is not None else None


class ProfileOut(BaseModel):
    user_id: uuid.UUID
    full_name: str
    diet: str
    allergens: list[str]
    default_budget: int | None
    default_city: str
    updated_at: datetime

    model_config = {"from_attributes": True}


class AddressCreateRequest(BaseModel):
    label: str = Field(default="Home", min_length=1, max_length=64)
    full_name: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=24)
    house_number: str = Field(default="", max_length=64)
    building: str = Field(default="", max_length=120)
    street: str = Field(min_length=2, max_length=255)
    area: str = Field(default="", max_length=120)
    city: str = Field(min_length=2, max_length=64)
    state: str = Field(default="", max_length=64)
    pin_code: str = Field(default="", max_length=16)
    delivery_instructions: str = Field(default="", max_length=255)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    is_default: bool = True

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            return ""
        digits = "".join(ch for ch in cleaned if ch.isdigit())
        if len(digits) < 7 or len(digits) > 15:
            raise ValueError("Phone number must contain 7 to 15 digits.")
        return cleaned

    @field_validator("pin_code")
    @classmethod
    def clean_pin(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            return ""
        if not (4 <= len(cleaned) <= 12) or not cleaned.replace(" ", "").replace("-", "").isalnum():
            raise ValueError("PIN code must be 4 to 12 alphanumeric characters.")
        return cleaned


class AddressUpdateRequest(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=64)
    full_name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=24)
    house_number: str | None = Field(default=None, max_length=64)
    building: str | None = Field(default=None, max_length=120)
    street: str | None = Field(default=None, min_length=2, max_length=255)
    area: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, min_length=2, max_length=64)
    state: str | None = Field(default=None, max_length=64)
    pin_code: str | None = Field(default=None, max_length=16)
    delivery_instructions: str | None = Field(default=None, max_length=255)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    is_default: bool | None = None

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return ""
        digits = "".join(ch for ch in cleaned if ch.isdigit())
        if len(digits) < 7 or len(digits) > 15:
            raise ValueError("Phone number must contain 7 to 15 digits.")
        return cleaned

    @field_validator("pin_code")
    @classmethod
    def clean_pin(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return ""
        if not (4 <= len(cleaned) <= 12) or not cleaned.replace(" ", "").replace("-", "").isalnum():
            raise ValueError("PIN code must be 4 to 12 alphanumeric characters.")
        return cleaned


class AddressOut(BaseModel):
    id: uuid.UUID
    label: str
    full_name: str = ""
    phone: str = ""
    house_number: str = ""
    building: str = ""
    street: str
    area: str = ""
    city: str
    state: str = ""
    pin_code: str = ""
    delivery_instructions: str = ""
    lat: float
    lng: float
    is_default: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    is_eval_user: bool
    profile: ProfileOut
    addresses: list[AddressOut] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class EvalTokenRequest(BaseModel):
    diet: str = Field(default="veg")
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", min_length=2, max_length=64)
    budget: int | None = Field(default=None, ge=1)

    @field_validator("diet")
    @classmethod
    def clean_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens(v)


class EvalTokenResponse(BaseModel):
    token: str
