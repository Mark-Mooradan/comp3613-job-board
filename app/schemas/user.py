from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, EmailStr, model_validator
from sqlmodel import SQLModel

from app.models.user import UserBase


class UserUpdate(SQLModel):
    username: str | None
    email: EmailStr | None


class AdminCreate(UserBase):
    role: str = "admin"


class RegularUserCreate(UserBase):
    role: str = "regular_user"


class UserResponse(SQLModel):
    id: int
    username: str
    email: EmailStr


class SignupRequest(SQLModel):
    username: str
    email: EmailStr
    password: str


class RoleAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["graduate", "employer"]
    programme: Literal["DCIT", "OTHER"] | None = None

    @model_validator(mode="after")
    def validate_programme(self) -> Self:
        if self.role == "graduate" and self.programme is None:
            raise ValueError("A verified programme is required for graduates")
        if self.role == "employer" and self.programme is not None:
            raise ValueError("Employers must not have a graduate programme")
        return self


class AssignedUserResponse(UserResponse):
    role: str
    programme: str | None
