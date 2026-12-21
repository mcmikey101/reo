from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, with_config
from typing_extensions import TypedDict

from app.schemas.strings import optional_text, required_text

Name = Annotated[str, Field(max_length=120), BeforeValidator(required_text)]
Industry = Annotated[Annotated[str, Field(max_length=120)] | None, BeforeValidator(optional_text)]


@with_config(ConfigDict(extra="forbid"))
class ProfileUpdate(TypedDict):
    name: Name


@with_config(ConfigDict(extra="forbid"))
class OrganizationUpdate(TypedDict, total=False):
    name: Name
    industry: Industry


@with_config(ConfigDict(extra="forbid"))
class SettingsUpdate(TypedDict, total=False):
    profile: ProfileUpdate
    organization: OrganizationUpdate


class ProfileOut(BaseModel):
    name: str
    email: str


class OrganizationOut(BaseModel):
    name: str
    industry: str | None


class SettingsOut(BaseModel):
    profile: ProfileOut
    organization: OrganizationOut
