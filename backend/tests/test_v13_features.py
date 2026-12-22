from __future__ import annotations

from datetime import date
import io
import zipfile

from fastapi.testclient import TestClient

from app.domain.cr_doc_checker import compare_sicr_vs_cr_doc, extract_cr_docx
from app.domain.eol_engine import compute_eol_components
from app.domain.ltb_engine import compute_ltb_row
from app.domain.vendor_match import match_supplier, normalize_supplier_name
from app.models import EolMapping, EolSupplierStock, LtbItem, SapMb51, SapMd04, SapStock, SicrChild, SicrPart


def _build_minimal_docx(paragraphs: list[str], table_rows: list[list[str]] | None = None) -> bytes:
    """Create a valid minimal .docx archive in memory for testing."""
    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    body_xml = []
    for txt in paragraphs:
        if txt.startswith("# "):
            body_xml.append(
                f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{esc(txt[2:])}</w:t></w:r></w:p>'
            )
        else:
            body_xml.append(f"<w:p><w:r><w:t>{esc(txt)}</w:t></w:r></w:p>")
    if table_rows:
        trs = []
        for row in table_rows:
            tcs = "".join(f"<w:tc><w:p><w:r><w:t>{esc(c)}</w:t></w:r></w:p></w:tc>" for c in row)
            trs.append(f"<w:tr>{tcs}</w:tr>")
        body_xml.append(f"<w:tbl>{''.join(trs)}</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_xml)}</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


def test_p1_9_mb51_only_101_and_102_ignores_122():
    today = date(2026, 4, 21)
    c = SicrChild(id="SICR-2026-0900-01", parent_uid="SICR-2026-0900", supplier="S", category="EOL", description="")
    c.parts = [SicrPart(sicr_id=c.id, nc="459800000900", name="BP", sz_imp="Y", sz_ld="2026-08-01")]

    ltb = LtbItem(
        id=1,
        dedup_key="k",
        sicr="SICR-2026-0900",
        item_nc="459800000900",
        item_type="Buy part",
        baseline_qty=100.0,
        baseline_date="2026-01-01",
    )
    mb51 = [
        SapMb51(nc="459800000900", post_date="2026-02-01", qty=30.0, mvt_type="101"),
        SapMb51(nc="459800000900", post_date="2026-02-05", qty=10.0, mvt_type="102"),
        SapMb51(nc="459800000900", post_date="2026-02-10", qty=99.0, mvt_type="122"),  # MUST be ignored!
        SapMb51(nc="459800000900", post_date="2026-02-12", qty=50.0, mvt_type="261"),  # MUST be ignored!
    ]
    row = compute_ltb_row(ltb, [], [c], mb51, set(), {}, today)
    assert row["consumed"] == 20.0
    assert row["remaining"] == 80.0
    assert row["reported_vs_calc_diff"] == 20.0

    # Same check on EOL engine
    mappings = [EolMapping(comp="C1", bp="459800000900", usage=1.0, sicr="SICR-2026-0900")]
    supp = {"C1": EolSupplierStock(comp_key="C1", qty=100.0, report_date="2026-01-01")}
    eol_res = compute_eol_components(mappings, supp, [c], [], {"459800000900": SapStock(nc="459800000900", stock_qty=0.0)}, {}, mb51, today)
    assert eol_res[0]["no_ltb"]["cons"] == 20.0
    assert eol_res[0]["no_ltb"]["now"] == 80.0


def test_vendor_fuzzy_matching_and_normalization():
    canonical = ["Murata Electronics Co., Ltd.", "Infineon Technologies AG", "苏州华芯电子有限公司"]
    assert normalize_supplier_name("Murata Electronics (China) Co., Ltd.") == normalize_supplier_name("Murata Electronics Co., Ltd.")
    assert normalize_supplier_name("苏州华芯电子科技有限公司") == "华芯"

    # Exact after suffix stripping
    m1 = match_supplier("Murata (Suzhou) Co., Ltd", canonical, {})
    assert m1["status"] == "auto" and m1["matched_supplier"] == canonical[0]

    # Fuzzy >= 0.85 unique suggestion (real typo: Infineonn vs Infineon -> 0.941)
    m2 = match_supplier("Infineonn Technologies AG", canonical, {})
    assert m2["status"] == "suggested" and m2["matched_supplier"] == canonical[1]
    assert m2["score"] >= 0.85

    # Alias memory wins immediately
    m3 = match_supplier("IFX-SZ", canonical, {normalize_supplier_name("IFX-SZ"): canonical[1]})
    assert m3["status"] == "auto" and m3["reason"] == "alias" and m3["matched_supplier"] == canonical[1]

    # Completely unknown -> unmatched
    m4 = match_supplier("Completely Different Vendor", canonical, {})
    assert m4["status"] == "unmatched"


def test_cr_docx_template_anchor_extraction_and_4way_compare():
    docx_bytes = _build_minimal_docx(
        paragraphs=[
            "Change Request CR218796 Summary",
            "Background note: historically referenced 4598-000-00022 in old platform.",
            "# Affected Objects",
        ],
        table_rows=[
            ["Affected Item", "Description"],
            ["4598 000 00011 REV B", "Main affected board"],
            ["459800000099", "Extra item listed in CR"],
        ],
    )
    ext = extract_cr_docx(docx_bytes)
    assert ext["detected_cr_id"] == "CR218796"
    by_nc = {x["nc"]: x for x in ext["extracted_items"]}
    assert by_nc["459800000011"]["rule_role"] == "affected"
    assert by_nc["459800000022"]["rule_role"] == "mentioned"
    assert by_nc["459800000099"]["rule_role"] == "affected"

    sicr_parts = [
        {"sicr_id": "SICR20260101001A", "nc": "459800000011", "raw": "459800000011"},
        {"sicr_id": "SICR20260101001A", "nc": "459800000022", "raw": "459800000022"},
        {"sicr_id": "SICR20260101001A", "nc": "459800000033", "raw": "459800000033"},
    ]
    comp = compare_sicr_vs_cr_doc(sicr_parts, ext["extracted_items"], {})
    st_map = {r["nc"]: r["compare_status"] for r in comp}
    assert st_map == {
        "459800000011": "affected",
        "459800000022": "mentioned",
        "459800000033": "missing",
        "459800000099": "extra",
    }


def test_v13_api_end_to_end_maintenance_ltb_history_cr_doc_and_vendor(tmp_path, monkeypatch):
    from dataclasses import replace

    from app import config, database, main
    from app.domain import cr_doc_checker
    from app.routers import import_admin_router, workflow_router

    db_file = tmp_path / "v13_test.db"
    patched = replace(
        config.settings,
        db_path=db_file,
        data_dir=tmp_path,
        auth_mode="header",
        require_sso=True,
        ai_base_url="",
        ai_model="",
    )
    for mod in (config, cr_doc_checker, import_admin_router, workflow_router):
        monkeypatch.setattr(mod, "settings", patched)

    database.init_db(db_file)
    app = main.create_app(patched)
    client = TestClient(app)
    admin_hdr = {"X-Forwarded-Email": "feng.feng@philips.com", "X-Forwarded-Preferred-Username": "Feng Feng"}
    viewer_hdr = {"X-Forwarded-Email": "viewer.test@philips.com", "X-Forwarded-Preferred-Username": "Viewer"}

    # Seed one SICR via Word intake + verify Viewer cannot delete
    with database.get_session_factory()() as db:
        c = SicrChild(id="SICR20260101001A", parent_uid="SICR20260101001", supplier="Murata Electronics Co., Ltd.", category="EOL", description="Test", crs_json=["CR218796"], import_batch_id="batch_1")
        p1 = SicrPart(sicr_id=c.id, nc="459800000011", name="P1", sz_imp="Y", sz_ld="2026-06-01", redesign="Y", apqp="N")
        p2 = SicrPart(sicr_id=c.id, nc="459800000022", name="P2", sz_imp="Y", sz_ld="2026-07-01", redesign="Y", apqp="N")
        p3 = SicrPart(sicr_id=c.id, nc="459800000033", name="P3", sz_imp="Y", sz_ld="2026-08-01", redesign="Y", apqp="N")
        ltb = LtbItem(dedup_key="k1", sicr="SICR20260101001", item_nc="459800000011", item_type="Buy part", qty=50.0, import_batch_id="batch_1")
        db.add_all([c, p1, p2, p3, ltb])
        db.commit()
        p1_id, ltb_id = p1.id, ltb.id

    # 1. Per-12NC ECO cut-in
    r_eco = client.put(
        "/api/sicr/SICR20260101001A/section/eco",
        headers=admin_hdr,
        json={"parts": {str(p1_id): {"cut_plan": "2026-05-10", "cut_act": "2026-05-12"}}},
    )
    assert r_eco.status_code == 200 and r_eco.json()["saved"] == 2
    detail = client.get("/api/sicr/SICR20260101001A", headers=admin_hdr).json()
    pmap = {p["nc"]: p for p in detail["parts"]}
    assert pmap["459800000011"]["close"]["ok"] is True
    assert pmap["459800000022"]["close"]["ok"] is False

    # 2. LTB baseline history
    assert client.put(f"/api/ltb/{ltb_id}/baseline", headers=admin_hdr, json={"baseline_qty": 80, "baseline_date": "2026-03-01", "note": "first count"}).status_code == 200
    assert client.put(f"/api/ltb/{ltb_id}/baseline", headers=admin_hdr, json={"baseline_qty": 65, "baseline_date": "2026-04-01", "note": "updated count"}).status_code == 200
    ltb_resp = client.get("/api/ltb", headers=admin_hdr).json()
    assert len(ltb_resp["rows"][0]["baseline_history"]) == 2
    assert ltb_resp["rows"][0]["baseline_qty"] == 65.0

    # 3. CR Word upload + AI fallback + Actions + Key View + manual confirm
    docx_bytes = _build_minimal_docx(
        ["CR218796", "Background mentions 459800000022 only.", "# Affected Objects"],
        [["Affected Item"], ["459800000011"]],
    )
    up = client.post(
        "/api/crs/upload-doc",
        headers=admin_hdr,
        data={"cr_id": "CR218796", "sicr_id": "SICR20260101001A"},
        files={"file": ("CR218796.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert up.status_code == 200
    uj = up.json()
    assert uj["ai_status"] == "unavailable"
    assert uj["counts"] == {"affected": 1, "mentioned": 1, "missing": 1, "extra": 0}

    kv = client.get("/api/key-view", headers=admin_hdr).json()
    assert kv["rows"][0]["cr_doc_status"][0]["covered"] == 1
    assert kv["rows"][0]["cr_doc_status"][0]["total"] == 3

    acts = client.get("/api/actions?only_mine=false", headers=admin_hdr).json()
    assert any("CR doc check (CR218796" in a["what"] for a in acts["rows"])

    docs = client.get("/api/crs/CR218796/documents", headers=admin_hdr).json()
    missing_chk = next(x for x in docs["active_checks"] if x["compare_status"] == "missing")
    # Reason required for not_needed
    assert client.post(f"/api/crs/checks/{missing_chk['id']}/confirm", headers=admin_hdr, json={"confirm_status": "not_needed", "reason": ""}).status_code == 400
    assert client.post(f"/api/crs/checks/{missing_chk['id']}/confirm", headers=admin_hdr, json={"confirm_status": "not_needed", "reason": "No physical change"}).status_code == 200

    # 4. Vendor owner fuzzy preview & alias save
    csv_bytes = "Vendor,SQE Owner,Buyer\nMurata (Suzhou) Electronics Co., Ltd.,Alice,Bob\n".encode("utf-8")
    vprev = client.post(
        "/api/owners/vendor-template/preview",
        headers=admin_hdr,
        files={"file": ("v.csv", csv_bytes, "text/csv")},
    ).json()
    assert vprev["counts"]["auto"] == 1
    assert vprev["auto"][0]["matched_supplier"] == "Murata Electronics Co., Ltd."

    # 5. Admin Data Maintenance: Viewer 403, missing DELETE confirm 400, init_mode gate, delete + snapshot + restore!
    assert client.get("/api/admin/maintenance/overview", headers=viewer_hdr).status_code == 403
    assert client.put("/api/admin/maintenance/settings", headers=admin_hdr, json={"init_mode": False}).status_code == 200
    assert client.post("/api/admin/maintenance/preview", headers=admin_hdr, json={"mode": "clear_all"}).status_code == 403
    assert client.post("/api/admin/maintenance/delete", headers=admin_hdr, json={"mode": "batch", "batch_id": "batch_1", "confirm_text": "NO"}).status_code == 400

    del_res = client.post("/api/admin/maintenance/delete", headers=admin_hdr, json={"mode": "batch", "batch_id": "batch_1", "confirm_text": "DELETE"})
    assert del_res.status_code == 200
    snap_name = del_res.json()["snapshot"]["name"]
    assert client.get("/api/admin/maintenance/overview", headers=admin_hdr).json()["counts"]["sicr"] == 0
    # Users & ChangeLog preserved!
    assert len(client.get("/api/admin/users", headers=admin_hdr).json()["users"]) >= 1
    assert len(client.get("/api/admin/changelog", headers=admin_hdr).json()["rows"]) >= 1

    # Restore from auto snapshot
    assert client.post(f"/api/admin/maintenance/restore/{snap_name}", headers=admin_hdr).status_code == 200
    assert client.get("/api/admin/maintenance/overview", headers=admin_hdr).json()["counts"]["sicr"] == 1
