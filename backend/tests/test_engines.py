from __future__ import annotations

from datetime import date

from app.domain.dates import edate, end_of_month, normalize_search
from app.domain.eol_engine import compute_eol_components
from app.domain.ltb_engine import compute_ltb_row
from app.domain.status_engine import (
    ApqpGroupSummary,
    build_nc_to_crs,
    child_cut_in,
    child_gap,
    child_priority,
    child_state,
    collect_t2_ncs,
    compute_apqp_group_map,
    coverage_bucket,
    effective_part,
    part_close_status,
)
from app.models import (
    ApqpGroup,
    CrItem,
    EolMapping,
    EolSupplierStock,
    LtbItem,
    SapMb51,
    SapMd04,
    SapStock,
    SicrChild,
    SicrPart,
)


def test_edate_and_coverage_priority_calendar_months():
    today = date(2026, 4, 21)
    assert edate(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert end_of_month(date(2026, 4, 21)) == date(2026, 4, 30)

    assert coverage_bucket("2026-04-01", today) == "Expired"
    assert coverage_bucket("2026-05-10", today) == "< 1M"
    assert coverage_bucket("2026-06-01", today) == "1–3M"
    assert coverage_bucket("2026-07-21", today) == "1–3M"
    assert coverage_bucket("2026-07-22", today) == "3–6M"
    assert coverage_bucket("2026-10-21", today) == "3–6M"
    assert coverage_bucket("2026-10-22", today) == "6–12M"
    assert coverage_bucket("2027-05-01", today) == "> 12M"
    assert coverage_bucket("NA", today) == "No impact"
    assert coverage_bucket(None, today) == "To confirm"

    c = SicrChild(id="SICR-2026-0001-01", parent_uid="SICR-2026-0001", supplier="S1", category="EOL", description="")
    c.parts = [SicrPart(sicr_id=c.id, nc="459800000001", name="P1", sz_imp="Y", sz_ld="2026-05-10")]
    assert child_priority(c, today) == "Critical"
    c.parts[0].sz_ld = "2026-06-15"
    assert child_priority(c, today) == "High"


def test_t2_inheritance_apqp_override_close_criteria_and_gap():
    c1 = SicrChild(
        id="SICR-2026-0100-01",
        parent_uid="SICR-2026-0100",
        supplier="VendorA",
        category="EOL",
        description="Change desc",
        s1_plan="2026-05-01",
        s1_act="2026-05-01",
        crs_json=["CR-1001"],
    )
    p_t2 = SicrPart(
        sicr_id=c1.id,
        nc="459800000010",
        name="Subcomp",
        tier="T2",
        used_in="459800000020",
        redesign="Y",
        apqp="Y",
        apqp_plan="2026-06-01",
        apqp_done="2026-06-05",
        sz_imp="Y",
        sz_ld="2026-06-10",
    )
    p_t1 = SicrPart(
        sicr_id=c1.id,
        nc="459800000020",
        name="BuyPart",
        tier="T1",
        redesign="N",
        apqp="Y",
        apqp_ref="PO-APQP-99",
        apqp_plan="2026-06-20",
        apqp_done=None,
        sz_imp="Y",
        sz_ld="2026-06-10",
    )
    c1.parts = [p_t2, p_t1]

    # Cross-SICR T2 propagation
    c2 = SicrChild(id="SICR-2026-0101-01", parent_uid="SICR-2026-0101", supplier="VendorA", category="EOL", description="")
    c2.parts = [SicrPart(sicr_id=c2.id, nc="459800000010", name="Subcomp", tier="T1")]
    t2_ncs = collect_t2_ncs([c1, c2])
    assert "459800000010" in t2_ncs

    # Group APQP override marks T1 APQP done
    groups = {"PO-APQP-99": ApqpGroup(ref="PO-APQP-99", plan_date="2026-06-15", done_date="2026-06-18")}
    gmap = compute_apqp_group_map([c1, c2], groups, t2_ncs)
    assert isinstance(gmap["PO-APQP-99"], ApqpGroupSummary)

    eff_t1 = effective_part(c1, p_t1, t2_ncs, gmap)
    assert eff_t1.redesign == "Y" and eff_t1.via_t2 is True
    assert eff_t1.done == "2026-06-18"

    # Cut-in falls back to APQP done + 14 days = 2026-07-02 -> after line-down 2026-06-10 => gap!
    ci = child_cut_in(c1, t2_ncs, gmap)
    assert ci == {"d": "2026-07-02", "t": "apqp"}
    assert child_gap(c1, t2_ncs, gmap) is True

    # Not ready to close until cut_act is filled
    ok, _ = part_close_status(c1, p_t1, t2_ncs, gmap)
    assert ok is False
    nc_to_crs = build_nc_to_crs([CrItem(id="CR-1001", wc_desc="Test", wc_status="Open", ncs_wc_json=["459800000020"], nodes_json={})])
    st = child_state(c1, t2_ncs, gmap, nc_to_crs)
    assert st["st"] == "Cut-in"

    # P1-6: Child-level cut_act alone does NOT close per-12NC part!
    c1.cut_act = "2026-06-25"
    ok_child_only, _ = part_close_status(c1, p_t1, t2_ncs, gmap)
    assert ok_child_only is False

    # Setting cut_act on the 12NC itself satisfies close condition ②
    p_t1.cut_act = "2026-06-25"
    ok2, reason2 = part_close_status(c1, p_t1, t2_ncs, gmap)
    assert ok2 is True and "Stage2 closed" in reason2
    st2 = child_state(c1, t2_ncs, gmap, nc_to_crs)
    assert st2["st"] == "Ready to close"


def test_eol_same_day_allocation_and_mb51_reversal():
    today = date(2026, 4, 21)
    c_crit = SicrChild(id="SICR-2026-0200-01", parent_uid="SICR-2026-0200", supplier="S", category="EOL", description="")
    c_crit.parts = [SicrPart(sicr_id=c_crit.id, nc="459800000100", name="CritPart", sz_imp="Y", sz_ld="2026-05-15")]

    c_low = SicrChild(id="SICR-2026-0201-01", parent_uid="SICR-2026-0201", supplier="S", category="EOL", description="")
    c_low.parts = [SicrPart(sicr_id=c_low.id, nc="459800000200", name="LowPart", sz_imp="Y", sz_ld="2027-06-01")]

    mappings = [
        EolMapping(comp="COMP-X", mpn="MPN-X", bp="459800000100", usage=2.0, sicr="SICR-2026-0200"),
        EolMapping(comp="COMP-X", mpn="MPN-X", bp="459800000200", usage=1.0, sicr="SICR-2026-0201"),
    ]
    # Supplier stock reported 20 on 2026-04-01; MB51 consumed 101 qty 2 (+4 comp) and reversed 102 qty 1 (-2 comp) => net 2 consumed => 18 remaining
    supp_stocks = {"COMP-X": EolSupplierStock(comp_key="COMP-X", qty=25.0, report_date="2026-04-01")}
    sap_stocks = {
        "459800000100": SapStock(nc="459800000100", stock_qty=0.0),
        "459800000200": SapStock(nc="459800000200", stock_qty=0.0),
    }
    md04 = {
        "459800000100": [SapMd04(nc="459800000100", demand_date="2026-05-10", qty=10.0)],
        "459800000200": [SapMd04(nc="459800000200", demand_date="2026-05-10", qty=10.0)],
    }
    mb51 = [
        SapMb51(nc="459800000100", post_date="2026-04-05", qty=2.0, mvt_type="101"),
        SapMb51(nc="459800000100", post_date="2026-04-06", qty=1.0, mvt_type="102"),
    ]

    res = compute_eol_components(mappings, supp_stocks, [c_crit, c_low], [], sap_stocks, md04, mb51, today)
    assert len(res) == 1
    comp = res[0]
    assert comp["no_ltb"]["cons"] == 2.0
    assert comp["no_ltb"]["now"] == 23.0
    bp_map = {b["bp"]: b for b in comp["bps"]}
    assert bp_map["459800000100"]["no_ltb"]["ld"] is None  # Critical covered!
    assert bp_map["459800000200"]["no_ltb"]["ld"] == "2026-05-10"  # Lower priority runs out first!


def test_ltb_12m_trend_3m_avg_and_runout():
    today = date(2026, 4, 21)
    c = SicrChild(
        id="SICR-2026-0300-01",
        parent_uid="SICR-2026-0300",
        supplier="Sup",
        category="EOL",
        description="",
        cut_plan="2026-10-01",
    )
    c.parts = [SicrPart(sicr_id=c.id, nc="459800000300", name="BP", sz_imp="Y", sz_ld="2026-08-01")]

    ltb = LtbItem(
        id=1,
        sicr="SICR-2026-0300",
        supplier="Sup",
        item_nc="459800000300",
        description="LTB Part",
        item_type="Buy part",
        po="4500001234",
        site="SZ",
        qty=100.0,
        baseline_qty=90.0,
        baseline_date="2026-01-01",
        updated_date="2025-12-01",  # > 90d stale
    )
    mb51 = [
        SapMb51(nc="459800000300", post_date="2026-01-15", qty=10.0, mvt_type="101"),
        SapMb51(nc="459800000300", post_date="2026-02-15", qty=20.0, mvt_type="101"),
        SapMb51(nc="459800000300", post_date="2026-03-15", qty=30.0, mvt_type="101"),
    ]
    row = compute_ltb_row(ltb, [], [c], mb51, set(), {}, today)
    assert row["consumed"] == 60.0
    assert row["remaining"] == 30.0
    assert row["avg_3m"] == 20.0  # (10+20+30)/3
    assert row["short"] is True  # runs out ~1.5 months after Apr 2026 < cut-in 2026-10-01
    assert row["stale"] is True
    assert len(row["months"]) == 12
    assert normalize_search("中文 备注-ABC") == "中文备注abc"
