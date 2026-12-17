from __future__ import annotations

import io
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.database import get_session_factory
from app.main import create_app
from app.models import ChangeLog, LtbItem, SicrChild, User

REAL_XLSX = Path(r"C:\Users\320305826\Downloads\SICR.xlsx")


def _make_client(tmp_path: Path, auth_mode: str = "header") -> TestClient:
    cfg = Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "test_sicr.db",
        auth_mode=auth_mode,
        bootstrap_admins=("feng.feng@philips.com", "yufeng.zhu@philips.com"),
        static_dir=tmp_path / "no_static",
    )
    app = create_app(cfg)
    return TestClient(app)


def _header(email: str, name: str = "") -> dict[str, str]:
    h = {"X-Forwarded-Email": email}
    if name:
        h["X-Forwarded-Preferred-Username"] = name
    return h


def _make_sample_docx() -> bytes:
    xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:r><w:t>Supplier Initiated Change Request</w:t></w:r></w:p>
        <w:tbl>
          <w:tr><w:tc><w:p><w:r><w:t>Supplier Name</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Test Supplier Co</w:t></w:r></w:p></w:tc></w:tr>
          <w:tr><w:tc><w:p><w:r><w:t>Detailed description of the change</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Component EOL - 中文说明测试</w:t></w:r></w:p></w:tc></w:tr>
          <w:tr><w:tc><w:p><w:r><w:t>Date of Notification</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>2026-04-15</w:t></w:r></w:p></w:tc></w:tr>
          <w:tr><w:tc><w:p><w:r><w:t>Last Time Buy</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Yes, LTB deadline 2026-09-30</w:t></w:r></w:p></w:tc></w:tr>
          <w:tr><w:tc><w:p><w:r><w:t>Philips 12NC</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Part Description</w:t></w:r></w:p></w:tc></w:tr>
          <w:tr><w:tc><w:p><w:r><w:t>4598-012-34561</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Power Supply Assembly</w:t></w:r></w:p></w:tc></w:tr>
        </w:tbl>
      </w:body>
    </w:document>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xml.encode("utf-8"))
    return buf.getvalue()


def test_sso_header_bootstrap_admin_and_viewer_rbac(tmp_path: Path):
    with _make_client(tmp_path, auth_mode="header") as client:
        # Unauthenticated /health works; /api/me returns 401
        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["db_journal_mode"].lower() == "wal"

        assert client.get("/api/me").status_code == 401

        # Bootstrap Admin (mixed case email normalized!)
        r_admin = client.get("/api/me", headers=_header("YuFeng.ZHU@philips.com", "YuFeng Zhu"))
        assert r_admin.status_code == 200
        assert r_admin.json()["is_admin"] is True
        assert "Admin" in r_admin.json()["roles"]

        # First-time unknown user auto-provisioned as Viewer
        r_viewer = client.get("/api/me", headers=_header("alice.new@philips.com", "Alice New"))
        assert r_viewer.status_code == 200
        assert r_viewer.json()["roles"] == ["Viewer"]
        assert r_viewer.json()["is_viewer_only"] is True

        # Viewer blocked from admin user creation (403)
        r_forbidden = client.post(
            "/api/admin/users",
            headers=_header("alice.new@philips.com"),
            json={"email": "bob@philips.com", "roles": ["MP"]},
        )
        assert r_forbidden.status_code == 403

        # Admin creates pre-provisioned Buyer user & upgrades Alice to R&D
        r_create = client.post(
            "/api/admin/users",
            headers=_header("feng.feng@philips.com"),
            json={"email": "bob.buyer@philips.com", "display_name": "Bob Buyer", "roles": ["Buyer"], "aliases": ["Bob"]},
        )
        assert r_create.status_code == 200
        users_resp = client.get("/api/admin/users", headers=_header("feng.feng@philips.com")).json()
        alice = next(u for u in users_resp["users"] if u["email"] == "alice.new@philips.com")
        r_upd = client.put(
            f"/api/admin/users/{alice['id']}",
            headers=_header("feng.feng@philips.com"),
            json={"roles": ["R&D"], "aliases": ["Alice New", "Alice"]},
        )
        assert r_upd.status_code == 200

        # Confirm Alice now has R&D role
        r_alice2 = client.get("/api/me", headers=_header("alice.new@philips.com"))
        assert r_alice2.json()["roles"] == ["R&D"]


def test_real_sicr_excel_import_ltb_dedup_and_full_api(tmp_path: Path):
    assert REAL_XLSX.exists(), f"Missing real test workbook {REAL_XLSX}"

    with _make_client(tmp_path, auth_mode="header") as client:
        admin_h = _header("feng.feng@philips.com", "Feng Feng")
        viewer_h = _header("viewer.only@philips.com", "Viewer User")

        # Import real SICR.xlsx
        with REAL_XLSX.open("rb") as fh:
            resp = client.post(
                "/api/imports/sicr-excel",
                headers=admin_h,
                files={"file": ("SICR.xlsx", fh.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
        assert resp.status_code == 200, resp.text
        stats = resp.json()["stats"]
        assert stats["sicr_children"] > 50
        assert stats["sicr_parts"] > 100
        assert stats["eol_mappings"] > 0
        assert stats["ltb_upserted"] > 0
        assert stats["owner_rules"] > 0

        # Verify dirty values cleaned in DB (no 1900 dates, no #VALUE!)
        factory = get_session_factory()
        with factory() as db:
            children = list(db.scalars(select(SicrChild)).all())
            for c in children:
                for d in (c.sicr_date, c.s1_plan, c.s1_act, c.cut_plan, c.cut_act):
                    if d:
                        assert not d.startswith("1900-"), f"Dirty date {d} in {c.id}"
                        assert "00:00:00" not in d
            ltbs = list(db.scalars(select(LtbItem)).all())
            assert all(l.site == "SZ" for l in ltbs)
            first_ltb_id = ltbs[0].id
            ltb_count_before = len(ltbs)

        # Set a user-maintained LTB baseline and re-import SICR.xlsx to verify (SICR, Item, PO) dedup preserves it!
        r_bl = client.put(
            f"/api/ltb/{first_ltb_id}/baseline",
            headers=admin_h,
            json={"baseline_qty": 777.0, "baseline_date": "2026-04-01"},
        )
        assert r_bl.status_code == 200

        with REAL_XLSX.open("rb") as fh:
            resp2 = client.post(
                "/api/imports/sicr-excel",
                headers=admin_h,
                files={"file": ("SICR.xlsx", fh.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
        assert resp2.status_code == 200
        assert resp2.json()["stats"]["ltb_upserted"] == ltb_count_before

        with factory() as db:
            ltbs_after = list(db.scalars(select(LtbItem)).all())
            assert len(ltbs_after) == ltb_count_before
            reloaded = db.get(LtbItem, first_ltb_id)
            assert reloaded is not None
            assert reloaded.baseline_qty == 777.0
            assert reloaded.baseline_date == "2026-04-01"

        # Verify Key View + Risky/Delayed combined filter fix!
        kv_all = client.get("/api/key-view", headers=admin_h).json()
        assert kv_all["kpis"]["open_parents"] > 50
        kv_rd = client.get("/api/key-view?status_statement=risky_delayed", headers=admin_h).json()
        assert kv_rd["total"] == kv_all["kpis"]["risky_delayed"]

        # Open a SICR detail, test Chinese remark, plan-date reason enforcement, and UTF-8 BOM CSV export
        sample_id = kv_all["rows"][0]["children"][0]["id"]
        det = client.get(f"/api/sicr/{sample_id}", headers=admin_h).json()
        assert det["id"] == sample_id

        # Viewer cannot add remark
        assert client.post(f"/api/sicr/{sample_id}/remarks", headers=viewer_h, json={"text": "nope"}).status_code == 403

        # Admin adds Chinese remark
        r_rem = client.post(
            f"/api/sicr/{sample_id}/remarks",
            headers=admin_h,
            json={"text": "供应商已确认LTB交期，准备ECN切换"},
        )
        assert r_rem.status_code == 200
        det2 = client.get(f"/api/sicr/{sample_id}", headers=admin_h).json()
        assert "供应商已确认LTB交期" in det2["comments"]

        # Set Stage1 Plan first (no reason needed), then change it (reason required!)
        r_p1 = client.put(
            f"/api/sicr/{sample_id}/section/rd",
            headers=admin_h,
            json={"child_fields": {"s1_plan": "2026-08-01"}, "parts": {}, "reason": "initial"},
        )
        assert r_p1.status_code == 200

        r_p2_fail = client.put(
            f"/api/sicr/{sample_id}/section/rd",
            headers=admin_h,
            json={"child_fields": {"s1_plan": "2026-09-01"}, "parts": {}, "reason": ""},
        )
        assert r_p2_fail.status_code == 400

        r_p2_ok = client.put(
            f"/api/sicr/{sample_id}/section/rd",
            headers=admin_h,
            json={"child_fields": {"s1_plan": "2026-09-01"}, "parts": {}, "reason": "等待测试报告"},
        )
        assert r_p2_ok.status_code == 200

        # CSV Export starts with UTF-8 BOM and contains Chinese text
        r_csv = client.get("/api/key-view/export", headers=admin_h)
        assert r_csv.status_code == 200
        assert r_csv.content.startswith(b"\xef\xbb\xbf")
        assert "供应商已确认LTB交期".encode("utf-8") in r_csv.content

        # Other module endpoints return 200 cleanly
        assert client.get("/api/actions?only_mine=false", headers=admin_h).status_code == 200
        assert client.get("/api/crs", headers=admin_h).status_code == 200
        assert client.get("/api/apqp", headers=admin_h).status_code == 200
        assert client.get("/api/eol", headers=admin_h).status_code == 200
        assert client.get("/api/ltb", headers=admin_h).status_code == 200
        assert client.get("/api/supplier-performance", headers=admin_h).status_code == 200
        assert client.get("/api/owners", headers=admin_h).status_code == 200
        assert client.get("/api/admin/changelog", headers=admin_h).status_code == 200


def test_word_intake_preview_and_create(tmp_path: Path):
    with _make_client(tmp_path, auth_mode="header") as client:
        admin_h = _header("feng.feng@philips.com", "Feng Feng")
        docx_bytes = _make_sample_docx()

        r_prev = client.post(
            "/api/word-intake/preview",
            headers=admin_h,
            files={"file": ("SICR-2026-0888_Vendor.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert r_prev.status_code == 200, r_prev.text
        prev = r_prev.json()
        assert prev["parent_uid"] == "SICR-2026-0888"
        assert prev["supplier"] == "Test Supplier Co"
        assert "中文说明测试" in prev["description"]
        assert prev["ltb"] == "Y"
        assert prev["ltb_due"] == "2026-09-30"
        assert len(prev["parts"]) == 1
        assert prev["parts"][0]["nc"] == "459801234561"

        r_cr = client.post(
            "/api/word-intake/create",
            headers=admin_h,
            json={
                "child_id": "SICR-2026-0888-01",
                "parent_uid": "SICR-2026-0888",
                "site": "SY",
                "supplier": prev["supplier"],
                "category": "EOL",
                "description": prev["description"],
                "sicr_date": prev["sicr_date"],
                "ltb": prev["ltb"],
                "ltb_due": prev["ltb_due"],
                "parts": prev["parts"],
                "eol_relations": [],
            },
        )
        assert r_cr.status_code == 200
        det = client.get("/api/sicr/SICR-2026-0888-01", headers=admin_h).json()
        assert det["supplier"] == "Test Supplier Co"
        assert len(det["parts"]) == 1
