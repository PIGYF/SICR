from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Iterable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, settings as default_settings
from app.database import get_db
from app.models import ChangeLog, SicrChild, User

ALL_ROLES: tuple[str, ...] = (
    "SICR Coordinator",
    "MP",
    "R&D",
    "SQE",
    "Procurement",
    "Buyer",
    "ECO",
    "Service",
    "Viewer",
    "Admin",
)

FUNC_META: dict[str, dict[str, str]] = {
    "coord": {"label": "SICR Coordinator", "short": "SICR Coordinator", "role": "SICR Coordinator", "owner_field": "coord_owner", "color": "#12b76a"},
    "mp": {"label": "MP – product", "short": "MP", "role": "MP", "owner_field": "mp_owner", "color": "#f79009"},
    "rd": {"label": "R&D – redesign", "short": "R&D", "role": "R&D", "owner_field": "rd_owner", "color": "#ef6820"},
    "sqe": {"label": "SQE – Tier-1 APQP", "short": "SQE", "role": "SQE", "owner_field": "sqe_owner", "color": "#7a5af8"},
    "sqe2": {"label": "SQE Tier-2 – T2 APQP", "short": "SQE Tier-2", "role": "SQE", "owner_field": "sqe2_owner", "color": "#c026d3"},
    "ppm": {"label": "Procurement – new material L/T", "short": "Procurement", "role": "Procurement", "owner_field": "ppm_owner", "color": "#e6a23c"},
    "buyer": {"label": "Buyer – site impact & line-down", "short": "Buyer", "role": "Buyer", "owner_field": "buyer_owner", "color": "#0086c9"},
    "eco": {"label": "ECO – cut-in", "short": "ECO", "role": "ECO", "owner_field": "eco_owner", "color": "#2e90fa"},
    "svc": {"label": "Service – SPS buy part", "short": "Service", "role": "Service", "owner_field": "svc_owner", "color": "#0e9384"},
}

OWNER_EDIT_ROLES: dict[str, tuple[str, ...]] = {
    "coord_owner": ("SICR Coordinator",),
    "mp_owner": ("MP", "SICR Coordinator"),
    "rd_owner": ("R&D", "SICR Coordinator"),
    "eco_owner": ("ECO", "SICR Coordinator"),
    "ppm_owner": ("Procurement", "SICR Coordinator"),
    "sqe_owner": ("Admin", "SICR Coordinator"),
    "sqe2_owner": ("SQE", "SICR Coordinator"),
    "buyer_owner": ("Admin", "SICR Coordinator"),
    "svc_owner": ("Service", "SICR Coordinator"),
}


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_person_name(name: str | None) -> str:
    if not name:
        return ""
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", name.lower())


def derive_display_name(email: str, preferred: str = "") -> str:
    if preferred and preferred.strip():
        return preferred.strip()
    local = email.split("@")[0]
    parts = [p for p in re.split(r"[._-]+", local) if p]
    if not parts:
        return email
    return " ".join(p.capitalize() for p in parts)


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def log_change(
    db: Session,
    user: "CurrentUser",
    obj_id: str,
    field: str,
    old_val: object,
    new_val: object,
    reason: str = "",
) -> None:
    db.add(
        ChangeLog(
            ts=now_str(),
            user_name=user.display_name,
            user_email=user.email,
            obj_id=str(obj_id),
            field=field,
            old_val="" if old_val is None else str(old_val),
            new_val="" if new_val is None else str(new_val),
            reason=reason or "",
        )
    )


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    display_name: str
    username: str
    department: str
    bu: str
    roles: tuple[str, ...]
    aliases: tuple[str, ...]

    def has_role(self, role: str) -> bool:
        return "Admin" in self.roles or role in self.roles

    def has_any_role(self, roles: Iterable[str]) -> bool:
        return "Admin" in self.roles or any(r in self.roles for r in roles)

    def is_viewer_only(self) -> bool:
        if not self.roles:
            return True
        return all(r == "Viewer" for r in self.roles)

    def matches_owner_name(self, owner_name: str | None) -> bool:
        if not owner_name or not owner_name.strip():
            return False
        target = normalize_person_name(owner_name)
        if not target:
            return False
        candidates = {
            normalize_person_name(self.display_name),
            normalize_person_name(self.username),
            normalize_person_name(self.email),
            normalize_person_name(self.email.split("@")[0]),
        }
        for alias in self.aliases:
            candidates.add(normalize_person_name(alias))
        # Also allow "First Last" vs "Last First" swaps for two-token names
        parts = [p for p in re.split(r"[\s,._-]+", self.display_name) if p]
        if len(parts) == 2:
            candidates.add(normalize_person_name(parts[1] + parts[0]))
        return target in candidates

    def can_edit_function(self, sicr: SicrChild | None, func_key: str) -> bool:
        meta = FUNC_META.get(func_key)
        if not meta:
            return False
        if self.has_role(meta["role"]):
            return True
        if sicr is not None:
            owner_val = getattr(sicr, meta["owner_field"], None)
            if self.matches_owner_name(owner_val):
                return True
        return False

    def can_edit_owner_field(self, owner_field: str) -> bool:
        allowed = OWNER_EDIT_ROLES.get(owner_field, ())
        return self.has_any_role(allowed)

    def can_edit_status_statement(self, sicr: SicrChild) -> bool:
        if self.has_role("SICR Coordinator"):
            return True
        for meta in FUNC_META.values():
            if self.matches_owner_name(getattr(sicr, meta["owner_field"], None)):
                return True
        return False


def ensure_bootstrap_admins(db: Session, cfg: Settings | None = None) -> None:
    cfg = cfg or default_settings
    changed = False
    for email in cfg.bootstrap_admins:
        norm = normalize_email(email)
        user = db.scalar(select(User).where(User.email == norm))
        if user is None:
            display = derive_display_name(norm)
            aliases = [display]
            if norm == "feng.feng@philips.com":
                aliases.append("Feng, Feng")
            elif norm == "yufeng.zhu@philips.com":
                aliases.extend(["Zhu, YuFeng", "Zhu Yufeng"])
            db.add(
                User(
                    email=norm,
                    display_name=display,
                    username=norm.split("@")[0],
                    roles_json=["Admin"],
                    aliases_json=aliases,
                    is_active=True,
                )
            )
            changed = True
        else:
            roles = list(user.roles_json or [])
            if "Admin" not in roles:
                roles.append("Admin")
                user.roles_json = roles
                changed = True
    if changed:
        db.commit()


def _upsert_login_user(
    db: Session,
    email: str,
    display_name: str,
    username: str,
    department: str,
    bu: str,
    cfg: Settings,
) -> User:
    norm = normalize_email(email)
    user = db.scalar(select(User).where(User.email == norm))
    now = datetime.now(timezone.utc)
    is_bootstrap = norm in cfg.bootstrap_admins
    if user is None:
        roles = ["Admin"] if is_bootstrap else ["Viewer"]
        resolved_name = derive_display_name(norm, display_name)
        user = User(
            email=norm,
            display_name=resolved_name,
            username=username or norm.split("@")[0],
            department=department,
            bu=bu,
            roles_json=roles,
            aliases_json=[resolved_name],
            is_active=True,
            last_login_at=now,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    dirty = False
    if display_name and not user.display_name:
        user.display_name = display_name
        dirty = True
    if username and not user.username:
        user.username = username
        dirty = True
    if department and user.department != department:
        user.department = department
        dirty = True
    if bu and user.bu != bu:
        user.bu = bu
        dirty = True
    if is_bootstrap and "Admin" not in (user.roles_json or []):
        user.roles_json = [*list(user.roles_json or []), "Admin"]
        dirty = True
    user.last_login_at = now
    dirty = True
    if dirty:
        db.commit()
        db.refresh(user)
    return user


def resolve_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> CurrentUser:
    cfg: Settings = getattr(request.app.state, "settings", default_settings)

    if cfg.auth_mode == "header":
        email = (request.headers.get(cfg.email_header) or "").strip()
        raw_user = (request.headers.get(cfg.user_header) or "").strip()
        preferred = (request.headers.get(cfg.name_header) or "").strip()
        dept = (request.headers.get(cfg.dept_header) or "").strip()
        bu = (request.headers.get(cfg.bu_header) or "").strip()

        if not email and "@" in raw_user:
            email = raw_user
        if not email:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="SSO authentication headers missing.",
            )
        user = _upsert_login_user(
            db,
            email=email,
            display_name=preferred or raw_user,
            username=raw_user,
            department=dept,
            bu=bu,
            cfg=cfg,
        )
    else:
        # Local dev mode: allow switching user via header or cookie, default to first bootstrap admin
        dev_email = (
            request.headers.get("X-Dev-User-Email")
            or request.cookies.get("sicr_dev_user")
            or (cfg.bootstrap_admins[0] if cfg.bootstrap_admins else "feng.feng@philips.com")
        ).strip()
        user = _upsert_login_user(
            db,
            email=dev_email,
            display_name="",
            username="",
            department="Dev",
            bu="SZSC",
            cfg=cfg,
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled. Contact Admin.",
        )

    return CurrentUser(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        username=user.username,
        department=user.department,
        bu=user.bu,
        roles=tuple(user.roles_json or ["Viewer"]),
        aliases=tuple(user.aliases_json or []),
    )


def require_roles(*roles: str):
    def _dep(user: CurrentUser = Depends(resolve_current_user)) -> CurrentUser:
        if not user.has_any_role(roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied. Required role: {', '.join(roles)}",
            )
        return user

    return _dep
