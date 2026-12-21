from sqlalchemy.orm import Session

from app.models import User
from app.schemas.settings import OrganizationOut, ProfileOut, SettingsOut, SettingsUpdate


def get_settings(user: User) -> SettingsOut:
    return SettingsOut(
        profile=ProfileOut.model_validate(user, from_attributes=True),
        organization=OrganizationOut.model_validate(user.organization, from_attributes=True),
    )


def update_settings(db: Session, user: User, changes: SettingsUpdate) -> SettingsOut:
    if "profile" in changes:
        user.name = changes["profile"]["name"]
    if "organization" in changes:
        organization = changes["organization"]
        if "name" in organization:
            user.organization.name = organization["name"]
        if "industry" in organization:
            user.organization.industry = organization["industry"]
    db.flush()
    result = get_settings(user)
    db.commit()
    return result
