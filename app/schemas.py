from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    avatar_url: str | None = Field(default=None, max_length=500)


class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=80)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class ProfileOut(Output):
    id: str
    email: str | None
    display_name: str | None
    avatar_url: str | None


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)


class GroupOut(Output):
    id: str
    name: str
    description: str | None
    created_by: str
    created_at: datetime


class MemberOut(Output):
    user_id: str
    role: str
    joined_at: datetime


class RoleUpdate(BaseModel):
    role: str = Field(pattern=r"^(admin|member)$")


class InviteCreate(BaseModel):
    expires_in_hours: int = Field(default=168, ge=1, le=720)
    max_uses: int = Field(default=1, ge=1, le=500)


class InviteAccept(BaseModel):
    code: str = Field(min_length=20, max_length=100)


class PlanCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=5000)
    location: str | None = Field(default=None, max_length=250)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    timezone: str = Field(default="UTC", min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.starts_at and self.ends_at and self.ends_at < self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        for value in (self.starts_at, self.ends_at):
            if value is not None and value.tzinfo is None:
                raise ValueError("Plan dates must include a timezone")
        return self


class PlanUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=5000)
    location: str | None = Field(default=None, max_length=250)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=80)


class PlanOut(Output):
    id: str
    group_id: str
    title: str
    description: str | None
    location: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    timezone: str
    created_by: str
    created_at: datetime


class PollCreate(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    options: list[str] = Field(min_length=2, max_length=20)


class VoteCreate(BaseModel):
    option_id: int


class ChecklistCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    plan_id: str | None = None
    assigned_to: str | None = None


class ChecklistUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    assigned_to: str | None = None
    is_complete: bool | None = None


class ChecklistOut(Output):
    id: str
    group_id: str
    plan_id: str | None
    title: str
    assigned_to: str | None
    is_complete: bool
    created_by: str
    created_at: datetime


class ExpenseCreate(BaseModel):
    description: str = Field(min_length=1, max_length=200)
    amount_minor: int = Field(gt=0, le=2_000_000_000)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    paid_by: str
    participants: list[str] = Field(min_length=1, max_length=100)


class ExpenseOut(Output):
    id: str
    group_id: str
    description: str
    amount_minor: int
    currency: str
    paid_by: str
    created_by: str
    created_at: datetime

