from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import ALL_ROLES, CurrentUser, FUNC_META, normalize_email, resolve_current_user
from app.config import Settings, settings as default_settings
from app.database import get_db
from app.models import User

router = APIRouter(prefix="/api", tags=["auth"])


@router.get("/me")
def get_me(request: Request, user: CurrentUser = Depends(resolve_current_user)):
    cfg: Settings = getattr(request.app.state, "settings", default_settings)
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "username": user.username,
        "department": user.department,
        "bu": user.bu,
        "roles": list(user.roles),
        "aliases": list(user.aliases),
        "is_admin": user.has_role("Admin"),
        "is_viewer_only": user.is_viewer_only(),
        "auth_mode": cfg.auth_mode,
        "logout_url": cfg.logout_url,
        "base_path": cfg.base_path,
        "all_roles": list(ALL_ROLES),
        "functions": [
            {"key": k, **v}
            for k, v in FUNC_META.items()
        ],
    }


@router.get("/users/directory")
def get_user_directory(
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    users = list(db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.display_name)).all())
    return [
        {
            "id": u.id,
            "email": u.email,
            "display_name": u.display_name,
            "roles": list(u.roles_json or []),
        }
        for u in users
    ]


class DevSwitchPayload(BaseModel):
    email: str


@router.post("/dev/switch-user")
def dev_switch_user(
    payload: DevSwitchPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    cfg: Settings = getattr(request.app.state, "settings", default_settings)
    if cfg.auth_mode != "dev":
        raise HTTPException(status_code=403, detail="User switching is only available in dev mode")
    norm = normalize_email(payload.email)
    if not norm or "@" not in norm:
        raise HTTPException(status_code=400, detail="Valid email required")
    response.set_cookie(
        key="sicr_dev_user",
        value=norm,
        httponly=False,
        samesite="lax",
        path="/",
    )
    return {"email": norm}
