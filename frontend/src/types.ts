export interface FunctionMeta {
  key: string
  label: string
  short: string
  role: string
  owner_field: string
  color: string
}

export interface MeUser {
  id: number
  email: string
  display_name: string
  username: string
  department: string
  bu: string
  roles: string[]
  aliases: string[]
  is_admin: boolean
  is_viewer_only: boolean
  auth_mode: 'dev' | 'header'
  logout_url: string
  base_path: string
  all_roles: string[]
  functions: FunctionMeta[]
}

export interface KeyViewChild {
  id: string
  suffix: string
  stage: string
  action_func: string | null
  action_owner: string
  due: string | null
  status_statement: string | null
  closed_at: string | null
}

export interface KeyViewPartSummary {
  sicr_id: string
  nc: string
  name: string
  tier: 'T1' | 'T2'
  product: string | null
}

export interface KeyViewRow {
  uid: string
  priority: string
  stage: string
  status_statement: string | null
  supplier: string
  category: string
  categories: string[]
  products: string[]
  line_down: string | null
  line_down_site: string | null
  coverage: string
  has_gap: boolean
  redesign: { needed: string | null; date: string | null; is_actual: boolean; crs: string[] }
  cr_doc_status?: {
    cr_id: string
    doc_uploaded: boolean
    version?: number
    ai_status?: string
    covered: number
    total: number
    missing: number
    mentioned: number
  }[]
  apqp: { needed: string | null; date: string | null; is_actual: boolean; refs: string[] }
  cut_in: { date: string | null; type: string | null; ready_to_close: boolean }
  children: KeyViewChild[]
  parts: KeyViewPartSummary[]
  remarks: { d: string; u: string; t: string; src: string }[]
  remark_count: number
  hit_ncs: string[]
}

export interface KeyViewResponse {
  kpis: {
    open_parents: number
    critical: number
    high: number
    gap: number
    risky_delayed: number
  }
  categories: string[]
  status_statements: string[]
  total: number
  rows: KeyViewRow[]
}

export interface SicrPartDetail {
  id: number
  nc: string
  name: string
  product: string | null
  product_cands: string[]
  tier: 'T1' | 'T2'
  used_in: string
  t2_supplier: string
  t2_parents: string[]
  impacted: boolean
  site: {
    SZ: { imp: string | null; ld: string | null; coverage: string | null }
    HFA: { imp: string | null; ld: string | null; coverage: string | null }
    Svc: { imp: string | null; ld: string | null; coverage: string | null }
  }
  line_down: string | null
  line_down_site: string | null
  redesign: string | null
  apqp: string | null
  apqp_ref: string
  apqp_plan: string | null
  apqp_done: string | null
  apqp_po: string
  new_nc: string | null
  new_lt: number | null
  ecn: string | null
  cut_plan: string | null
  cut_act: string | null
  cut_in: { d: string | null; t: string | null } | null
  gap: boolean
  ltb: { flag: string | null; qty: number | null; due: string | null }
  effective: {
    redesign: string | null
    apqp: string | null
    plan: string | null
    done: string | null
    via_t2: boolean
    group: { ref: string; plan: string | null; done: string | null; count: number } | null
  }
  cr: { k: string; t: string; crs: string[] }
  close: { ok: boolean; reason: string }
  missing: { f: string; t: string }[]
}

export interface SicrDetail {
  id: string
  parent_uid: string
  siblings: string[]
  crb_owner: string | null
  supplier: string
  category: string
  description: string
  function: string | null
  sicr_date: string | null
  tracker_stage: string | null
  s1_plan: string | null
  s1_act: string | null
  cut_plan: string | null
  cut_act: string | null
  crs: string[]
  cr_display: string
  rfs: string
  impacted_design_authorities: string
  tier2_supplier: string
  ltb_status: string
  if_ltb: string
  ltb_due_date: string
  sps_buy_part_number: string
  status_statement: string | null
  closed_at: string | null
  comments: string
  last_update: string | null
  products: string[]
  owners: Record<string, string>
  computed: {
    priority: string
    coverage: string
    line_down: string | null
    line_down_site: string | null
    cut_in: { d: string | null; t: string | null } | null
    if_gap: boolean
    state: { st: string; f: string | null; due: string | null }
    action_owner: string
    ready_count: number
    part_count: number
    all_ready: boolean
    has_t2: boolean
    svc_relevant: boolean
    missing_by_func: Record<string, { f: string; t: string }[]>
  }
  permissions: {
    functions: Record<string, boolean>
    owners: Record<string, boolean>
    description: boolean
    status_statement: boolean
    remark: boolean
  }
  parts: SicrPartDetail[]
  apqp_ref_suggestions: string[]
  parent_statuses: { id: number; ts: string; user: string; text: string }[]
  changelogs: {
    id: number
    ts: string
    user: string
    field: string
    old: string
    new: string
    reason: string
  }[]
}
