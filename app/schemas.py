from datetime import datetime

from pydantic import BaseModel, Field


class LinkCreate(BaseModel):
    url: str = Field(..., max_length=2048)
    custom_code: str | None = Field(default=None, max_length=32)


class LinkOut(BaseModel):
    code: str
    short_url: str
    long_url: str
    clicks: int
    created_at: datetime
    last_clicked_at: datetime | None


class SignUp(BaseModel):
    name: str = Field(..., max_length=80)
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=128)


class SignIn(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=128)


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    created_at: datetime
    google_linked: bool
    has_password: bool
