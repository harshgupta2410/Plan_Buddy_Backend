from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import ensure_profile
from app.models import Group, Membership, Profile


def require_member(group_id: str, db: Session = Depends(get_db), profile: Profile = Depends(ensure_profile)) -> Membership:
    membership = db.scalar(select(Membership).where(Membership.group_id == group_id, Membership.user_id == profile.id))
    if not membership:
        raise HTTPException(status_code=404, detail="Group not found")
    return membership


def require_manager(membership: Membership = Depends(require_member)) -> Membership:
    if membership.role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Group owner or admin role required")
    return membership


def require_group(group_id: str, db: Session = Depends(get_db)) -> Group:
    group = db.get(Group, group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")
    return group
