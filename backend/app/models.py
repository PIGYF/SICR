from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    username: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    department: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    bu: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    roles_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    aliases_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SicrChild(Base):
    __tablename__ = "sicr_children"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parent_uid: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    crb_owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    supplier: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(128), nullable=False, default="Checking")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    function: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sicr_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tracker_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)

    coord_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    mp_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    buyer_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ppm_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    rd_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sqe_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sqe2_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    eco_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    svc_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)

    s1_plan: Mapped[str | None] = mapped_column(String(16), nullable=True)
    s1_act: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cut_plan: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cut_act: Mapped[str | None] = mapped_column(String(16), nullable=True)
    crs_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    comments: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_update: Mapped[str | None] = mapped_column(String(16), nullable=True)
    material_lt: Mapped[str | None] = mapped_column(String(64), nullable=True)
    closed_at: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Extra SICR info fields from 03_Open_SICR_List
    rfs: Mapped[str | None] = mapped_column(String(128), nullable=True)
    impacted_design_authorities: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tier2_supplier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ltb_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sps_buy_part_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status_statement: Mapped[str | None] = mapped_column(String(32), nullable=True)
    import_batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    parts: Mapped[list["SicrPart"]] = relationship(
        "SicrPart",
        back_populates="sicr",
        cascade="all, delete-orphan",
        order_by="SicrPart.id",
    )


class SicrPart(Base):
    __tablename__ = "sicr_parts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sicr_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sicr_children.id", ondelete="CASCADE"), index=True, nullable=False
    )
    nc: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    product: Mapped[str | None] = mapped_column(String(128), nullable=True)
    product_cands_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    tier: Mapped[str] = mapped_column(String(8), nullable=False, default="T1")  # T1 / T2
    used_in: Mapped[str | None] = mapped_column(Text, nullable=True)
    t2_supplier: Mapped[str | None] = mapped_column(String(255), nullable=True)

    sz_imp: Mapped[str | None] = mapped_column(String(4), nullable=True)  # Y / N / None
    sz_ld: Mapped[str | None] = mapped_column(String(16), nullable=True)
    hfa_imp: Mapped[str | None] = mapped_column(String(4), nullable=True)
    hfa_ld: Mapped[str | None] = mapped_column(String(16), nullable=True)
    svc_imp: Mapped[str | None] = mapped_column(String(4), nullable=True)
    svc_ld: Mapped[str | None] = mapped_column(String(16), nullable=True)

    redesign: Mapped[str | None] = mapped_column(String(4), nullable=True)
    apqp: Mapped[str | None] = mapped_column(String(4), nullable=True)
    apqp_ref: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    apqp_plan: Mapped[str | None] = mapped_column(String(16), nullable=True)
    apqp_done: Mapped[str | None] = mapped_column(String(16), nullable=True)
    apqp_po: Mapped[str | None] = mapped_column(String(255), nullable=True)

    new_nc: Mapped[str | None] = mapped_column(String(64), nullable=True)
    new_lt: Mapped[float | None] = mapped_column(Float, nullable=True)
    ecn: Mapped[str | None] = mapped_column(String(128), nullable=True)

    ltb_flag: Mapped[str | None] = mapped_column(String(4), nullable=True)
    ltb_qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    ltb_due: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # P1-6: per-12NC cut-in plan/actual dates (ECO section)
    cut_plan: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cut_act: Mapped[str | None] = mapped_column(String(16), nullable=True)

    sicr: Mapped["SicrChild"] = relationship("SicrChild", back_populates="parts")


class CrItem(Base):
    __tablename__ = "cr_items"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    wc_desc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    wc_status: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    ncs_wc_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    nodes_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    import_batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class ApqpGroup(Base):
    __tablename__ = "apqp_groups"

    ref: Mapped[str] = mapped_column(String(128), primary_key=True)
    plan_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    done_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    import_batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class EolMapping(Base):
    __tablename__ = "eol_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    comp: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    mpn: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    comp_desc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    bp: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    bp_desc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    usage: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    sicr: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    inv: Mapped[float | None] = mapped_column(Float, nullable=True)
    demand: Mapped[float | None] = mapped_column(Float, nullable=True)
    supp_stock: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="Manual")
    import_batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)


class EolSupplierStock(Base):
    __tablename__ = "eol_supplier_stocks"

    comp_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    qty: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    report_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class LtbItem(Base):
    __tablename__ = "ltb_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedup_key: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    sicr: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    uids_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    supplier: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    item_nc: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    item_type: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    ltb_type: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    po: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    site: Mapped[str] = mapped_column(String(32), nullable=False, default="SZ")

    unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    already_consumed: Mapped[float | None] = mapped_column(Float, nullable=True)
    rest_opo: Mapped[float | None] = mapped_column(Float, nullable=True)
    vendor_liab: Mapped[float | None] = mapped_column(Float, nullable=True)
    excess: Mapped[float | None] = mapped_column(Float, nullable=True)

    ltb_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ltb_coverage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    rest_coverage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    redesign_risk: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    opo_stock: Mapped[float | None] = mapped_column(Float, nullable=True)

    # User-maintained baseline (preserved across Excel re-uploads!)
    baseline_qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    baseline_updated_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    import_batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)


class LtbBaselineHistory(Base):
    __tablename__ = "ltb_baseline_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ltb_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ltb_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    baseline_qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")


class SapStock(Base):
    __tablename__ = "sap_stocks"

    nc: Mapped[str] = mapped_column(String(32), primary_key=True)
    stock_qty: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    import_batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class SapMd04(Base):
    __tablename__ = "sap_md04"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nc: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    demand_date: Mapped[str] = mapped_column(String(16), nullable=False)
    qty: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    import_batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)


class SapMb51(Base):
    __tablename__ = "sap_mb51"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nc: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    post_date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    qty: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mvt_type: Mapped[str] = mapped_column(String(16), nullable=False, default="101")
    import_batch_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)


class VendorOwner(Base):
    __tablename__ = "vendor_owners"

    vendor: Mapped[str] = mapped_column(String(255), primary_key=True)
    sqe_owner: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    buyer_owner: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    is_manual_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class VendorAlias(Base):
    __tablename__ = "vendor_aliases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alias_raw: Mapped[str] = mapped_column(String(255), nullable=False)
    alias_norm: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    canonical_supplier: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    confirmed_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    confirmed_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")


class OwnerRule(Base):
    __tablename__ = "owner_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)  # rd / eco / product
    match_key: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_name: Mapped[str] = mapped_column(String(128), nullable=False)


class ParentStatus(Base):
    __tablename__ = "parent_statuses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_uid: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    user_name: Mapped[str] = mapped_column(String(128), nullable=False)
    user_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False)


class ChangeLog(Base):
    __tablename__ = "change_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    user_name: Mapped[str] = mapped_column(String(128), nullable=False)
    user_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    obj_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    field: Mapped[str] = mapped_column(String(128), nullable=False)
    old_val: Mapped[str] = mapped_column(Text, nullable=False, default="")
    new_val: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ImportLog(Base):
    __tablename__ = "import_logs"

    kind: Mapped[str] = mapped_column(String(64), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    imported_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    imported_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")


class ImportBatch(Base):
    __tablename__ = "import_batches"

    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stats_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    imported_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    imported_at: Mapped[str] = mapped_column(String(32), index=True, nullable=False, default="")
    deleted_at: Mapped[str | None] = mapped_column(String(32), nullable=True)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSON, nullable=False, default=dict)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")


class CrDocument(Base):
    __tablename__ = "cr_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cr_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    stored_path: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    ai_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unavailable")  # ok / unavailable / error
    ai_model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    ai_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    extracted_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    linked_sicrs_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    uploaded_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    uploaded_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")


class CrDocumentCheck(Base):
    __tablename__ = "cr_document_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("cr_documents.id", ondelete="CASCADE"), index=True, nullable=False
    )
    cr_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    sicr_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    nc: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    raw_token: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    source_side: Mapped[str] = mapped_column(String(16), nullable=False, default="both")  # sicr / cr / both
    compare_status: Mapped[str] = mapped_column(String(32), nullable=False)  # affected / mentioned / missing / extra
    ai_role: Mapped[str] = mapped_column(String(32), nullable=False, default="")  # affected / new / mentioned
    section_hint: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    evidence: Mapped[str] = mapped_column(Text, nullable=False, default="")
    confirm_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")  # pending / confirmed / not_needed
    confirm_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    confirmed_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    confirmed_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")
