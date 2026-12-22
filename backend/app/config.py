from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _parse_bool(val: str | None, default: bool = False) -> bool:
    if val is None or val == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 18003
    base_path: str = "/sicr"
    data_dir: Path = PROJECT_ROOT / "data"
    db_path: Path = PROJECT_ROOT / "data" / "sicr.db"
    static_dir: Path = BACKEND_ROOT / "static"

    auth_mode: str = "dev"  # "header" (OMM Nginx SSO) or "dev"
    require_sso: bool = False
    user_header: str = "X-Forwarded-User"
    name_header: str = "X-Forwarded-Preferred-Username"
    email_header: str = "X-Forwarded-Email"
    dept_header: str = "X-Forwarded-Department"
    bu_header: str = "X-Forwarded-Bu"
    role_header: str = "X-Forwarded-Role"
    logout_url: str = "/_auth/logout"

    bootstrap_admins: tuple[str, ...] = field(
        default_factory=lambda: ("feng.feng@philips.com", "yufeng.zhu@philips.com")
    )
    allow_reset: bool = False

    # AI service for CR Word 12NC classification (OpenAI-compatible /v1/chat/completions; works with Ollama too)
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    ai_timeout: float = 45.0
    ai_use_proxy: bool = False

    @property
    def snapshots_dir(self) -> Path:
        return self.data_dir / "snapshots"

    @property
    def cr_docs_dir(self) -> Path:
        return self.data_dir / "cr_docs"

    @classmethod
    def load(cls) -> "Settings":
        env_file = PROJECT_ROOT / ".env"
        local = dotenv_values(env_file, encoding="utf-8-sig") if env_file.exists() else {}

        def get(key: str, default: str = "") -> str:
            v = os.getenv(key)
            if v is not None and v.strip() != "":
                return v.strip()
            lv = local.get(key)
            if lv is not None and str(lv).strip() != "":
                return str(lv).strip()
            return default

        data_dir = Path(get("SICR_DATA_DIR", str(PROJECT_ROOT / "data"))).resolve()
        db_path_raw = get("SICR_DB_PATH", "")
        db_path = Path(db_path_raw).resolve() if db_path_raw else (data_dir / "sicr.db")
        static_dir_raw = get("SICR_STATIC_DIR", "")
        static_dir = Path(static_dir_raw).resolve() if static_dir_raw else (BACKEND_ROOT / "static")

        admins_raw = get(
            "SICR_BOOTSTRAP_ADMINS",
            "feng.feng@philips.com,yufeng.zhu@philips.com",
        )
        admins = tuple(
            sorted({a.strip().lower() for a in admins_raw.split(",") if a.strip()})
        )

        base_path = get("SICR_BASE_PATH", "/sicr").rstrip("/")
        if base_path and not base_path.startswith("/"):
            base_path = "/" + base_path

        auth_mode = get("SICR_AUTH_MODE", "dev").lower()
        require_sso = _parse_bool(get("SICR_REQUIRE_SSO", ""), default=(auth_mode == "header"))

        return cls(
            host=get("HOST", "127.0.0.1"),
            port=int(get("PORT", "18003")),
            base_path=base_path,
            data_dir=data_dir,
            db_path=db_path,
            static_dir=static_dir,
            auth_mode=auth_mode,
            require_sso=require_sso,
            user_header=get("SICR_AUTH_USER_HEADER", "X-Forwarded-User"),
            name_header=get("SICR_AUTH_NAME_HEADER", "X-Forwarded-Preferred-Username"),
            email_header=get("SICR_AUTH_EMAIL_HEADER", "X-Forwarded-Email"),
            dept_header=get("SICR_AUTH_DEPT_HEADER", "X-Forwarded-Department"),
            bu_header=get("SICR_AUTH_BU_HEADER", "X-Forwarded-Bu"),
            role_header=get("SICR_AUTH_ROLE_HEADER", "X-Forwarded-Role"),
            logout_url=get("SICR_AUTH_LOGOUT_URL", "/_auth/logout"),
            bootstrap_admins=admins,
            allow_reset=_parse_bool(get("SICR_ALLOW_RESET", ""), default=False),
            ai_base_url=get("SICR_AI_BASE_URL", "").rstrip("/"),
            ai_api_key=get("SICR_AI_API_KEY", ""),
            ai_model=get("SICR_AI_MODEL", ""),
            ai_timeout=float(get("SICR_AI_TIMEOUT", "45")),
            ai_use_proxy=_parse_bool(get("SICR_AI_USE_PROXY", ""), default=False),
        )


settings = Settings.load()
