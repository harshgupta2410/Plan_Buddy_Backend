from datetime import datetime, timedelta, timezone
import hashlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_group, require_manager, require_member
from app.core.database import get_db
from app.core.security import bearer, current_claims, ensure_profile
from app.core.supabase_auth import auth_request
from app.models import (Activity, ChecklistItem, Expense, ExpenseSplit, Group, Invitation,
                        Membership, Notification, Plan, Poll, PollOption, PollVote, Profile)
from app.schemas import (ChecklistCreate, ChecklistOut, ChecklistUpdate, ExpenseCreate, ExpenseOut,
                         GroupCreate, GroupOut, InviteAccept, InviteCreate, MemberOut, PlanCreate,
                         LoginRequest, PlanOut, PlanUpdate, PollCreate, ProfileOut, ProfileUpdate,
                         RoleUpdate, SignupRequest, VoteCreate)

router = APIRouter(prefix="/api/v1")


@router.post("/auth/signup", tags=["auth"])
async def signup(payload: SignupRequest):
    auth_payload: dict[str, object] = {
        "email": payload.email,
        "password": payload.password,
    }
    if payload.display_name:
        auth_payload["data"] = {"display_name": payload.display_name}
    return await auth_request("signup", payload=auth_payload)


@router.post("/auth/login", tags=["auth"])
async def login(payload: LoginRequest):
    return await auth_request("token?grant_type=password", payload={
        "email": payload.email,
        "password": payload.password,
    })


@router.post("/auth/logout", tags=["auth"])
async def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    _: dict = Depends(current_claims),
):
    if credentials is None:
        raise HTTPException(status_code=401, detail="Bearer token required")
    await auth_request("logout", access_token=credentials.credentials)
    return {"message": "Logged out successfully"}


def add_activity(db: Session, group_id: str, actor_id: str, kind: str, summary: str) -> None:
    db.add(Activity(group_id=group_id, actor_id=actor_id, event_type=kind, summary=summary))
    members = db.scalars(select(Membership.user_id).where(Membership.group_id == group_id, Membership.user_id != actor_id)).all()
    for user_id in members:
        db.add(Notification(user_id=user_id, group_id=group_id, title="Group update", body=summary))


def require_group_user(db: Session, group_id: str, user_id: str) -> None:
    if not db.scalar(select(Membership.id).where(Membership.group_id == group_id, Membership.user_id == user_id)):
        raise HTTPException(status_code=422, detail="All referenced users must belong to this group")


@router.get("/health", tags=["system"])
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ok", "service": "planbuddy-api"}


@router.get("/me", response_model=ProfileOut, tags=["profiles"])
def get_me(profile: Profile = Depends(ensure_profile)):
    return profile


@router.patch("/me", response_model=ProfileOut, tags=["profiles"])
def update_me(payload: ProfileUpdate, db: Session = Depends(get_db), profile: Profile = Depends(ensure_profile)):
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)
    db.commit()
    db.refresh(profile)
    return profile


@router.get("/groups", response_model=list[GroupOut], tags=["groups"])
def list_groups(db: Session = Depends(get_db), profile: Profile = Depends(ensure_profile)):
    return db.scalars(select(Group).join(Membership).where(Membership.user_id == profile.id).order_by(Group.created_at.desc())).all()


@router.post("/groups", response_model=GroupOut, status_code=201, tags=["groups"])
def create_group(payload: GroupCreate, db: Session = Depends(get_db), profile: Profile = Depends(ensure_profile)):
    group = Group(name=payload.name.strip(), description=payload.description, created_by=profile.id)
    db.add(group)
    db.flush()
    db.add(Membership(group_id=group.id, user_id=profile.id, role="owner"))
    add_activity(db, group.id, profile.id, "group.created", f"Created group {group.name}")
    db.commit()
    db.refresh(group)
    return group


@router.get("/groups/{group_id}", response_model=GroupOut, tags=["groups"])
def get_group(group: Group = Depends(require_group), _: Membership = Depends(require_member)):
    return group


@router.get("/groups/{group_id}/members", response_model=list[MemberOut], tags=["groups"])
def list_members(group_id: str, db: Session = Depends(get_db), _: Membership = Depends(require_member)):
    return db.scalars(select(Membership).where(Membership.group_id == group_id).order_by(Membership.joined_at)).all()


@router.delete("/groups/{group_id}/members/me", status_code=204, tags=["groups"])
def leave_group(group_id: str, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    if membership.role == "owner":
        owners = db.scalar(select(func.count()).select_from(Membership).where(Membership.group_id == group_id, Membership.role == "owner"))
        if owners <= 1:
            raise HTTPException(status_code=409, detail="Transfer ownership before leaving this group")
    db.delete(membership)
    db.commit()


@router.patch("/groups/{group_id}/members/{user_id}/role", response_model=MemberOut, tags=["groups"])
def update_member_role(group_id: str, user_id: str, payload: RoleUpdate, db: Session = Depends(get_db), owner: Membership = Depends(require_member)):
    if owner.role != "owner":
        raise HTTPException(status_code=403, detail="Only the group owner can change member roles")
    if user_id == owner.user_id:
        raise HTTPException(status_code=409, detail="Use ownership transfer to change the owner's role")
    member = db.scalar(select(Membership).where(Membership.group_id == group_id, Membership.user_id == user_id))
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    member.role = payload.role
    db.commit()
    db.refresh(member)
    return member


@router.post("/groups/{group_id}/transfer-ownership", response_model=MemberOut, tags=["groups"])
def transfer_ownership(group_id: str, new_owner_id: str, db: Session = Depends(get_db), owner: Membership = Depends(require_member)):
    if owner.role != "owner":
        raise HTTPException(status_code=403, detail="Only the group owner can transfer ownership")
    if new_owner_id == owner.user_id:
        raise HTTPException(status_code=422, detail="Choose another group member as the new owner")
    new_owner = db.scalar(select(Membership).where(Membership.group_id == group_id, Membership.user_id == new_owner_id))
    if not new_owner:
        raise HTTPException(status_code=404, detail="New owner must already be a group member")
    owner.role = "admin"
    new_owner.role = "owner"
    db.commit()
    db.refresh(new_owner)
    return new_owner


@router.delete("/groups/{group_id}", status_code=204, tags=["groups"])
def delete_group(group_id: str, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only the group owner can delete this group")
    group = require_group(db, group_id)
    db.delete(group)
    db.commit()


@router.post("/groups/{group_id}/invites", status_code=201, tags=["invitations"])
def create_invite(group_id: str, payload: InviteCreate, db: Session = Depends(get_db), membership: Membership = Depends(require_manager)):
    raw = secrets.token_urlsafe(32)
    invite = Invitation(group_id=group_id, code_hash=hashlib.sha256(raw.encode()).hexdigest(), created_by=membership.user_id,
                        expires_at=datetime.now(timezone.utc) + timedelta(hours=payload.expires_in_hours), max_uses=payload.max_uses)
    db.add(invite)
    db.commit()
    return {"code": raw, "expires_at": invite.expires_at, "max_uses": invite.max_uses}


@router.post("/invites/accept", status_code=201, tags=["invitations"])
def accept_invite(payload: InviteAccept, db: Session = Depends(get_db), profile: Profile = Depends(ensure_profile)):
    digest = hashlib.sha256(payload.code.encode()).hexdigest()
    invite = db.scalar(select(Invitation).where(Invitation.code_hash == digest).with_for_update())
    if not invite or invite.revoked or invite.expires_at <= datetime.now(timezone.utc) or invite.uses >= invite.max_uses:
        raise HTTPException(status_code=404, detail="Invite is invalid, expired, revoked, or fully used")
    existing = db.scalar(select(Membership).where(Membership.group_id == invite.group_id, Membership.user_id == profile.id))
    if existing:
        raise HTTPException(status_code=409, detail="Already a member of this group")
    invite.uses += 1
    db.add(Membership(group_id=invite.group_id, user_id=profile.id, role="member"))
    add_activity(db, invite.group_id, profile.id, "group.member_joined", "A new member joined")
    db.commit()
    return {"group_id": invite.group_id, "joined": True}


@router.delete("/groups/{group_id}/invites/{invite_id}", status_code=204, tags=["invitations"])
def revoke_invite(group_id: str, invite_id: int, db: Session = Depends(get_db), _: Membership = Depends(require_manager)):
    invite = db.scalar(select(Invitation).where(Invitation.id == invite_id, Invitation.group_id == group_id))
    if not invite:
        raise HTTPException(status_code=404, detail="Invite not found")
    invite.revoked = True
    db.commit()


@router.get("/groups/{group_id}/plans", response_model=list[PlanOut], tags=["plans"])
def list_plans(group_id: str, db: Session = Depends(get_db), _: Membership = Depends(require_member)):
    return db.scalars(select(Plan).where(Plan.group_id == group_id).order_by(Plan.starts_at)).all()


@router.post("/groups/{group_id}/plans", response_model=PlanOut, status_code=201, tags=["plans"])
def create_plan(group_id: str, payload: PlanCreate, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    plan = Plan(group_id=group_id, created_by=membership.user_id, **payload.model_dump())
    db.add(plan)
    db.flush()
    add_activity(db, group_id, membership.user_id, "plan.created", "A plan was created")
    db.commit()
    db.refresh(plan)
    return plan


@router.patch("/groups/{group_id}/plans/{plan_id}", response_model=PlanOut, tags=["plans"])
def update_plan(group_id: str, plan_id: str, payload: PlanUpdate, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    plan = db.scalar(select(Plan).where(Plan.id == plan_id, Plan.group_id == group_id))
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    if membership.role not in {"owner", "admin"} and plan.created_by != membership.user_id:
        raise HTTPException(status_code=403, detail="Only the creator or a group admin can edit this plan")
    changes = payload.model_dump(exclude_unset=True)
    if any(key in changes and changes[key] is None for key in ("title", "timezone")):
        raise HTTPException(status_code=422, detail="title and timezone cannot be null")
    starts_at = changes.get("starts_at", plan.starts_at)
    ends_at = changes.get("ends_at", plan.ends_at)
    if starts_at and ends_at and ends_at < starts_at:
        raise HTTPException(status_code=422, detail="ends_at must be after starts_at")
    for value in (starts_at, ends_at):
        if value is not None and value.tzinfo is None:
            raise HTTPException(status_code=422, detail="Plan dates must include a timezone")
    for key, value in changes.items():
        setattr(plan, key, value)
    add_activity(db, group_id, membership.user_id, "plan.updated", "A plan was updated")
    db.commit()
    db.refresh(plan)
    return plan


@router.delete("/groups/{group_id}/plans/{plan_id}", status_code=204, tags=["plans"])
def delete_plan(group_id: str, plan_id: str, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    plan = db.scalar(select(Plan).where(Plan.id == plan_id, Plan.group_id == group_id))
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    if membership.role not in {"owner", "admin"} and plan.created_by != membership.user_id:
        raise HTTPException(status_code=403, detail="Only the creator or a group admin can delete this plan")
    db.delete(plan)
    add_activity(db, group_id, membership.user_id, "plan.deleted", "A plan was deleted")
    db.commit()


@router.post("/groups/{group_id}/polls", status_code=201, tags=["polls"])
def create_poll(group_id: str, payload: PollCreate, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    poll = Poll(group_id=group_id, question=payload.question.strip(), created_by=membership.user_id,
                options=[PollOption(label=o.strip()) for o in payload.options])
    if any(not option.label for option in poll.options):
        raise HTTPException(status_code=422, detail="Poll options cannot be blank")
    db.add(poll)
    db.flush()
    add_activity(db, group_id, membership.user_id, "poll.created", "A poll was created")
    db.commit()
    return {"id": poll.id, "group_id": group_id, "question": poll.question,
            "options": [{"id": o.id, "label": o.label} for o in poll.options], "is_closed": False}


@router.get("/groups/{group_id}/polls", tags=["polls"])
def list_polls(group_id: str, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    polls = db.scalars(select(Poll).where(Poll.group_id == group_id).order_by(Poll.created_at.desc())).all()
    result = []
    for poll in polls:
        options = db.scalars(select(PollOption).where(PollOption.poll_id == poll.id).order_by(PollOption.id)).all()
        vote = db.scalar(select(PollVote).where(PollVote.poll_id == poll.id, PollVote.user_id == membership.user_id))
        counts = dict(db.execute(select(PollVote.option_id, func.count(PollVote.id)).where(PollVote.poll_id == poll.id).group_by(PollVote.option_id)).all())
        result.append({"id": poll.id, "group_id": group_id, "question": poll.question, "is_closed": poll.is_closed,
                       "created_at": poll.created_at, "my_option_id": vote.option_id if vote else None,
                       "options": [{"id": option.id, "label": option.label, "votes": counts.get(option.id, 0)} for option in options]})
    return result


@router.post("/groups/{group_id}/polls/{poll_id}/vote", tags=["polls"])
def vote_poll(group_id: str, poll_id: str, payload: VoteCreate, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    poll = db.scalar(select(Poll).where(Poll.id == poll_id, Poll.group_id == group_id))
    if not poll:
        raise HTTPException(status_code=404, detail="Poll not found")
    if poll.is_closed:
        raise HTTPException(status_code=409, detail="Poll is closed")
    if not db.scalar(select(PollOption.id).where(PollOption.id == payload.option_id, PollOption.poll_id == poll_id)):
        raise HTTPException(status_code=422, detail="Option does not belong to this poll")
    vote = db.scalar(select(PollVote).where(PollVote.poll_id == poll_id, PollVote.user_id == membership.user_id))
    if vote:
        vote.option_id = payload.option_id
    else:
        db.add(PollVote(poll_id=poll_id, option_id=payload.option_id, user_id=membership.user_id))
    add_activity(db, group_id, membership.user_id, "poll.vote_cast", "A poll vote was recorded")
    db.commit()
    return {"poll_id": poll_id, "option_id": payload.option_id, "saved": True}


@router.get("/groups/{group_id}/polls/{poll_id}/results", tags=["polls"])
def poll_results(group_id: str, poll_id: str, db: Session = Depends(get_db), _: Membership = Depends(require_member)):
    poll = db.scalar(select(Poll).where(Poll.id == poll_id, Poll.group_id == group_id))
    if not poll:
        raise HTTPException(status_code=404, detail="Poll not found")
    rows = db.execute(select(PollOption.id, PollOption.label, func.count(PollVote.id).label("votes"))
                      .outerjoin(PollVote, PollVote.option_id == PollOption.id)
                      .where(PollOption.poll_id == poll_id).group_by(PollOption.id).order_by(PollOption.id)).all()
    return {"poll_id": poll_id, "is_closed": poll.is_closed,
            "results": [{"option_id": r.id, "label": r.label, "votes": r.votes} for r in rows]}


@router.post("/groups/{group_id}/polls/{poll_id}/close", tags=["polls"])
def close_poll(group_id: str, poll_id: str, db: Session = Depends(get_db), membership: Membership = Depends(require_manager)):
    poll = db.scalar(select(Poll).where(Poll.id == poll_id, Poll.group_id == group_id))
    if not poll:
        raise HTTPException(status_code=404, detail="Poll not found")
    poll.is_closed = True
    add_activity(db, group_id, membership.user_id, "poll.closed", "A poll was closed")
    db.commit()
    return {"poll_id": poll_id, "is_closed": True}


@router.get("/groups/{group_id}/checklist", response_model=list[ChecklistOut], tags=["checklist"])
def list_checklist(group_id: str, db: Session = Depends(get_db), _: Membership = Depends(require_member)):
    return db.scalars(select(ChecklistItem).where(ChecklistItem.group_id == group_id).order_by(ChecklistItem.created_at.desc())).all()


@router.post("/groups/{group_id}/checklist", response_model=ChecklistOut, status_code=201, tags=["checklist"])
def create_checklist_item(group_id: str, payload: ChecklistCreate, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    if payload.assigned_to:
        require_group_user(db, group_id, payload.assigned_to)
    if payload.plan_id and not db.scalar(select(Plan.id).where(Plan.id == payload.plan_id, Plan.group_id == group_id)):
        raise HTTPException(status_code=422, detail="Plan does not belong to this group")
    item = ChecklistItem(group_id=group_id, created_by=membership.user_id, **payload.model_dump())
    db.add(item)
    add_activity(db, group_id, membership.user_id, "checklist.item_created", "A checklist item was added")
    db.commit()
    db.refresh(item)
    return item


@router.patch("/groups/{group_id}/checklist/{item_id}", response_model=ChecklistOut, tags=["checklist"])
def update_checklist_item(group_id: str, item_id: str, payload: ChecklistUpdate, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    item = db.scalar(select(ChecklistItem).where(ChecklistItem.id == item_id, ChecklistItem.group_id == group_id))
    if not item:
        raise HTTPException(status_code=404, detail="Checklist item not found")
    values = payload.model_dump(exclude_unset=True)
    if values.get("assigned_to"):
        require_group_user(db, group_id, values["assigned_to"])
    for key, value in values.items():
        setattr(item, key, value)
    add_activity(db, group_id, membership.user_id,
                 "checklist.item_completed" if values.get("is_complete") else "checklist.item_updated",
                 "A checklist item was updated")
    db.commit()
    db.refresh(item)
    return item


@router.delete("/groups/{group_id}/checklist/{item_id}", status_code=204, tags=["checklist"])
def delete_checklist_item(group_id: str, item_id: str, db: Session = Depends(get_db), _: Membership = Depends(require_manager)):
    item = db.scalar(select(ChecklistItem).where(ChecklistItem.id == item_id, ChecklistItem.group_id == group_id))
    if not item:
        raise HTTPException(status_code=404, detail="Checklist item not found")
    db.delete(item)
    add_activity(db, group_id, membership.user_id, "checklist.item_deleted", "A checklist item was removed")
    db.commit()


@router.get("/groups/{group_id}/expenses", response_model=list[ExpenseOut], tags=["expenses"])
def list_expenses(group_id: str, db: Session = Depends(get_db), _: Membership = Depends(require_member)):
    return db.scalars(select(Expense).where(Expense.group_id == group_id).order_by(Expense.created_at.desc())).all()


@router.post("/groups/{group_id}/expenses", response_model=ExpenseOut, status_code=201, tags=["expenses"])
def create_expense(group_id: str, payload: ExpenseCreate, db: Session = Depends(get_db), membership: Membership = Depends(require_member)):
    participants = list(dict.fromkeys(payload.participants))
    if membership.user_id not in participants:
        participants.append(membership.user_id)
    require_group_user(db, group_id, payload.paid_by)
    for user_id in participants:
        require_group_user(db, group_id, user_id)
    expense = Expense(group_id=group_id, created_by=membership.user_id, description=payload.description,
                      amount_minor=payload.amount_minor, currency=payload.currency, paid_by=payload.paid_by)
    db.add(expense)
    db.flush()
    quotient, remainder = divmod(payload.amount_minor, len(participants))
    for index, user_id in enumerate(participants):
        db.add(ExpenseSplit(expense_id=expense.id, user_id=user_id, amount_minor=quotient + (index < remainder)))
    add_activity(db, group_id, membership.user_id, "expense.created", "A group expense was added")
    db.commit()
    db.refresh(expense)
    return expense


@router.get("/groups/{group_id}/expenses/balances", tags=["expenses"])
def expense_balances(group_id: str, db: Session = Depends(get_db), _: Membership = Depends(require_member)):
    expenses = db.scalars(select(Expense).where(Expense.group_id == group_id)).all()
    balances: dict[str, dict[str, int]] = {}
    for expense in expenses:
        currency_balances = balances.setdefault(expense.currency, {})
        currency_balances[expense.paid_by] = currency_balances.get(expense.paid_by, 0) + expense.amount_minor
        splits = db.scalars(select(ExpenseSplit).where(ExpenseSplit.expense_id == expense.id)).all()
        for split in splits:
            currency_balances[split.user_id] = currency_balances.get(split.user_id, 0) - split.amount_minor
    return {"balances_minor": balances}


@router.get("/groups/{group_id}/activity", tags=["activity"])
def group_activity(group_id: str, limit: int = Query(default=30, ge=1, le=100), db: Session = Depends(get_db), _: Membership = Depends(require_member)):
    items = db.scalars(select(Activity).where(Activity.group_id == group_id).order_by(Activity.created_at.desc()).limit(limit)).all()
    return [{"id": i.id, "actor_id": i.actor_id, "event_type": i.event_type, "summary": i.summary, "created_at": i.created_at} for i in items]


@router.get("/notifications", tags=["notifications"])
def my_notifications(limit: int = Query(default=30, ge=1, le=100), db: Session = Depends(get_db), profile: Profile = Depends(ensure_profile)):
    items = db.scalars(select(Notification).where(Notification.user_id == profile.id).order_by(Notification.created_at.desc()).limit(limit)).all()
    return [{"id": i.id, "group_id": i.group_id, "title": i.title, "body": i.body, "is_read": i.is_read, "created_at": i.created_at} for i in items]


@router.post("/notifications/{notification_id}/read", tags=["notifications"])
def mark_notification_read(notification_id: int, db: Session = Depends(get_db), profile: Profile = Depends(ensure_profile)):
    item = db.scalar(select(Notification).where(Notification.id == notification_id, Notification.user_id == profile.id))
    if not item:
        raise HTTPException(status_code=404, detail="Notification not found")
    item.is_read = True
    db.commit()
    return {"id": item.id, "is_read": True}
