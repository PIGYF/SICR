import React, { useEffect, useState } from 'react'
import { apiGet, apiPost, apiPut } from '../api'
import { CoverageBadge, PriorityBadge, StageBadge, StatusStatementBadge } from '../components/Badges'
import { CrDocModal } from '../components/CrDocModal'
import type { MeUser, SicrDetail } from '../types'

interface Props {
  sicrId: string
  me: MeUser
  onBack: () => void
  onSelectSicr: (id: string) => void
  notify: (msg: string, isErr?: boolean) => void
}

const OWNER_FIELDS: { key: string; label: string }[] = [
  { key: 'coord_owner', label: 'SICR Coordinator' },
  { key: 'mp_owner', label: 'MP' },
  { key: 'rd_owner', label: 'R&D' },
  { key: 'sqe_owner', label: 'SQE (Tier-1)' },
  { key: 'sqe2_owner', label: 'SQE (Tier-2)' },
  { key: 'ppm_owner', label: 'Procurement' },
  { key: 'buyer_owner', label: 'Buyer' },
  { key: 'eco_owner', label: 'ECO' },
  { key: 'svc_owner', label: 'Service' },
]

export function SicrDetailPage({ sicrId, me, onBack, onSelectSicr, notify }: Props) {
  const [data, setData] = useState<SicrDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)

  // Info & Owners state
  const [desc, setDesc] = useState('')
  const [statusStmt, setStatusStmt] = useState('')
  const [owners, setOwners] = useState<Record<string, string>>({})
  const [showOwners, setShowOwners] = useState(false)

  // Editable section drafts
  const [childDraft, setChildDraft] = useState<Record<string, string>>({})
  const [partDraft, setPartDraft] = useState<Record<string, Record<string, string>>>({})
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [openSecs, setOpenSecs] = useState<Record<string, boolean>>({
    coord: true,
    mp: true,
    buyer: true,
    rd: true,
    sqe: true,
    sqe2: false,
    ppm: true,
    eco: true,
    svc: false,
  })

  // Remarks & modals
  const [remarkText, setRemarkText] = useState('')
  const [parentStatusText, setParentStatusText] = useState('')
  const [showAddT2, setShowAddT2] = useState(false)
  const [t2Form, setT2Form] = useState({ nc: '', name: '', used_in: '', t2_supplier: '' })
  const [showClose, setShowClose] = useState(false)
  const [closeReason, setCloseReason] = useState('')
  const [showCrDoc, setShowCrDoc] = useState(false)
  const [ecoBatchPlan, setEcoBatchPlan] = useState('')
  const [ecoBatchAct, setEcoBatchAct] = useState('')

  async function load() {
    setLoading(true)
    try {
      const res = await apiGet<SicrDetail>(`/sicr/${encodeURIComponent(sicrId)}`)
      setData(res)
      setDesc(res.description || '')
      setStatusStmt(res.status_statement || '')
      setOwners({ ...res.owners })
      setChildDraft({
        rfs: res.rfs || '',
        crs: (res.crs || []).join(', '),
        s1_plan: res.s1_plan || '',
        s1_act: res.s1_act || '',
        cut_plan: res.cut_plan || '',
        cut_act: res.cut_act || '',
        sps_buy_part_number: res.sps_buy_part_number || '',
      })
      const pd: Record<string, Record<string, string>> = {}
      for (const p of res.parts) {
        pd[String(p.id)] = {
          product: p.product || '',
          sz_imp: p.site.SZ.imp || '',
          sz_ld: p.site.SZ.ld || '',
          hfa_imp: p.site.HFA.imp || '',
          hfa_ld: p.site.HFA.ld || '',
          svc_imp: p.site.Svc.imp || '',
          svc_ld: p.site.Svc.ld || '',
          tier: p.tier,
          used_in: p.used_in || '',
          t2_supplier: p.t2_supplier || '',
          redesign: p.redesign || '',
          apqp: p.apqp || '',
          apqp_ref: p.apqp_ref || '',
          apqp_plan: p.apqp_plan || '',
          apqp_done: p.apqp_done || '',
          apqp_po: p.apqp_po || '',
          new_lt: p.new_lt !== null && p.new_lt !== undefined ? String(p.new_lt) : '',
          ecn: p.ecn || '',
          cut_plan: p.cut_plan || '',
          cut_act: p.cut_act || '',
        }
      }
      setPartDraft(pd)
      setOpenSecs((prev) => ({
        ...prev,
        sqe2: res.computed.has_t2,
        svc: res.computed.svc_relevant,
      }))
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [sicrId])

  function setPartField(partId: number, field: string, value: string) {
    setPartDraft((prev) => ({
      ...prev,
      [String(partId)]: { ...(prev[String(partId)] || {}), [field]: value },
    }))
  }

  function bulkSetField(partIds: number[], field: string, value: string) {
    setPartDraft((prev) => {
      const next = { ...prev }
      for (const id of partIds) {
        next[String(id)] = { ...(next[String(id)] || {}), [field]: value }
      }
      return next
    })
  }

  async function saveInfo(updateDesc: boolean, updateStatus: boolean) {
    setSaving(true)
    try {
      await apiPut(`/sicr/${encodeURIComponent(sicrId)}/info`, {
        description: desc,
        status_statement: statusStmt || null,
        update_description: updateDesc,
        update_status_statement: updateStatus,
      })
      notify('Saved SICR information')
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function saveOwners() {
    setSaving(true)
    try {
      const res = await apiPut<{ saved: number }>(`/sicr/${encodeURIComponent(sicrId)}/owners`, { owners })
      notify(`Saved ${res.saved} owner change(s)`)
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function saveSection(funcKey: string, childFields: string[], partFields: string[], partIds?: number[]) {
    if (!data) return
    setSaving(true)
    try {
      const cf: Record<string, string> = {}
      for (const f of childFields) cf[f] = childDraft[f] ?? ''
      const pf: Record<string, Record<string, string>> = {}
      const targetIds = partIds ?? data.parts.map((p) => p.id)
      for (const pid of targetIds) {
        const d = partDraft[String(pid)] || {}
        pf[String(pid)] = {}
        for (const f of partFields) pf[String(pid)][f] = d[f] ?? ''
      }
      const res = await apiPut<{ saved: number }>(
        `/sicr/${encodeURIComponent(sicrId)}/section/${funcKey}`,
        { child_fields: cf, parts: pf, reason: reasons[funcKey] || '' }
      )
      notify(res.saved > 0 ? `Saved ${res.saved} change(s)` : 'No changes detected')
      setReasons((prev) => ({ ...prev, [funcKey]: '' }))
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function addRemark() {
    if (!remarkText.trim()) return
    setSaving(true)
    try {
      await apiPost(`/sicr/${encodeURIComponent(sicrId)}/remarks`, { text: remarkText })
      setRemarkText('')
      notify('Remark added')
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function addParentStatus() {
    if (!parentStatusText.trim()) return
    setSaving(true)
    try {
      await apiPost(`/sicr/${encodeURIComponent(sicrId)}/parent-status`, { text: parentStatusText })
      setParentStatusText('')
      notify('Parent status added')
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function handleAddT2() {
    setSaving(true)
    try {
      await apiPost(`/sicr/${encodeURIComponent(sicrId)}/parts/t2`, t2Form)
      setShowAddT2(false)
      setT2Form({ nc: '', name: '', used_in: '', t2_supplier: '' })
      notify('Added Tier-2 12NC')
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function handleCloseSicr() {
    setSaving(true)
    try {
      await apiPost(`/sicr/${encodeURIComponent(sicrId)}/close`, { override_reason: closeReason })
      setShowClose(false)
      setCloseReason('')
      notify('SICR closed')
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  if (loading || !data) {
    return <div className="empty-state">Loading SICR {sicrId}...</div>
  }

  const perms = data.permissions
  const t1Parts = data.parts.filter((p) => p.tier === 'T1')
  const t2Parts = data.parts.filter((p) => p.tier === 'T2')
  const missingByFunc = data.computed.missing_by_func

  function secHeader(key: string, title: string, color: string) {
    const canEdit = !!perms.functions[key]
    const missCount = (missingByFunc[key] || []).length
    return (
      <div
        className="sec-head"
        style={{ borderLeftColor: color }}
        onClick={() => setOpenSecs((p) => ({ ...p, [key]: !p[key] }))}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <strong>{openSecs[key] ? '▾' : '▸'} {title}</strong>
          {missCount > 0 && <span className="badge b-amber">{missCount} pending</span>}
          {canEdit ? <span className="badge b-green">Editable</span> : <span className="badge b-gray">Read-only</span>}
        </div>
        <span className="muted" style={{ fontSize: 12 }}>
          Owner: {data?.owners[me.functions.find((f) => f.key === key)?.owner_field || ''] || 'Unassigned'}
        </span>
      </div>
    )
  }

  return (
    <div>
      {/* Top Breadcrumb & Sibling Switcher */}
      <div className="toolbar">
        <button className="btn btn-sm" onClick={onBack}>← Back to Key View</button>
        <span className="mono" style={{ fontWeight: 700, fontSize: 15 }}>{data.id}</span>
        <PriorityBadge value={data.computed.priority} />
        <StageBadge value={data.computed.state.st} />
        <StatusStatementBadge value={data.status_statement} />
        {data.computed.if_gap && <span className="badge b-red">GAP</span>}
        {data.closed_at && <span className="badge b-green">Closed {data.closed_at}</span>}
        <div style={{ flex: 1 }} />
        {data.siblings.length > 1 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            <span className="muted" style={{ fontSize: 12 }}>Siblings:</span>
            {data.siblings.map((sid) => (
              <button
                key={sid}
                className={`btn btn-sm mono ${sid === data.id ? 'btn-primary' : ''}`}
                onClick={() => onSelectSicr(sid)}
              >
                {sid.slice(15) || sid}
              </button>
            ))}
          </div>
        )}
        {!data.closed_at && perms.functions.coord && (
          <button className="btn btn-sm btn-primary" onClick={() => setShowClose(true)}>
            Close SICR ({data.computed.ready_count}/{data.computed.part_count} ready)
          </button>
        )}
      </div>

      {/* Summary Strip */}
      <div className="card" style={{ marginBottom: 12 }}>
        <div className="card-body">
          <div className="grid-3">
            <div>
              <div className="muted" style={{ fontSize: 11 }}>Supplier / Category</div>
              <div style={{ fontWeight: 600 }}>{data.supplier || '—'}</div>
              <div className="muted" style={{ fontSize: 12 }}>{data.category} · CRB: {data.crb_owner || '—'}</div>
            </div>
            <div>
              <div className="muted" style={{ fontSize: 11 }}>Line-down / Coverage / Cut-in</div>
              <div className="mono" style={{ fontWeight: 600 }}>
                LD: {data.computed.line_down || '—'} {data.computed.line_down_site ? `(${data.computed.line_down_site})` : ''}
                {' · '}
                <CoverageBadge value={data.computed.coverage} />
              </div>
              <div className="mono" style={{ fontSize: 12, marginTop: 3 }}>
                Cut-in: {data.computed.cut_in?.d || '—'} {data.computed.cut_in?.t ? `(${data.computed.cut_in.t})` : ''}
              </div>
            </div>
            <div>
              <div className="muted" style={{ fontSize: 11 }}>Action Owner / LTB / CRs</div>
              <div><strong>{data.computed.action_owner || '—'}</strong></div>
              <div className="muted" style={{ fontSize: 12 }}>
                LTB: {data.if_ltb || '—'} {data.ltb_due_date ? `(due ${data.ltb_due_date})` : ''} · CR: {data.cr_display || '—'}
              </div>
            </div>
          </div>

          <div className="grid-2" style={{ marginTop: 12, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
            <div>
              <label className="field-label">Description of the Change (EN / 中文)</label>
              <div style={{ display: 'flex', gap: 6 }}>
                <textarea
                  rows={2}
                  style={{ flex: 1 }}
                  value={desc}
                  disabled={!perms.description}
                  onChange={(e) => setDesc(e.target.value)}
                />
                {perms.description && (
                  <button className="btn btn-sm" disabled={saving} onClick={() => saveInfo(true, false)}>
                    Save
                  </button>
                )}
              </div>
            </div>
            <div>
              <label className="field-label">Status Statement (Owners / Coordinator / Admin)</label>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                <select
                  value={statusStmt}
                  disabled={!perms.status_statement}
                  onChange={(e) => setStatusStmt(e.target.value)}
                >
                  <option value="">— Not set —</option>
                  {['On Track', 'Risky', 'Delayed', 'Hold', 'Closed'].map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
                {perms.status_statement && (
                  <button className="btn btn-sm" disabled={saving} onClick={() => saveInfo(false, true)}>
                    Save
                  </button>
                )}
                <button className="btn btn-sm" style={{ marginLeft: 'auto' }} onClick={() => setShowOwners(!showOwners)}>
                  {showOwners ? 'Hide Owners' : 'Edit Owners'}
                </button>
              </div>
            </div>
          </div>

          {showOwners && (
            <div style={{ marginTop: 12, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
              <div className="grid-3">
                {OWNER_FIELDS.map((of) => (
                  <div key={of.key}>
                    <label className="field-label">{of.label}</label>
                    <input
                      type="text"
                      style={{ width: '100%' }}
                      value={owners[of.key] || ''}
                      disabled={!perms.owners[of.key]}
                      onChange={(e) => setOwners({ ...owners, [of.key]: e.target.value })}
                    />
                  </div>
                ))}
              </div>
              <div style={{ marginTop: 10 }}>
                <button className="btn btn-primary btn-sm" disabled={saving} onClick={saveOwners}>
                  Save Owners
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 1. SICR Coordinator */}
      <div className="sec-card">
        {secHeader('coord', '1. SICR Coordinator — RFS & CR Numbers', '#12b76a')}
        {openSecs.coord && (
          <div className="sec-body">
            <div className="grid-2">
              <div>
                <label className="field-label">RFS</label>
                <input
                  type="text"
                  style={{ width: '100%' }}
                  disabled={!perms.functions.coord}
                  value={childDraft.rfs || ''}
                  onChange={(e) => setChildDraft({ ...childDraft, rfs: e.target.value })}
                />
              </div>
              <div>
                <label className="field-label">CR Numbers (comma-separated)</label>
                <input
                  type="text"
                  className="mono"
                  style={{ width: '100%' }}
                  disabled={!perms.functions.coord}
                  value={childDraft.crs || ''}
                  onChange={(e) => setChildDraft({ ...childDraft, crs: e.target.value })}
                />
              </div>
            </div>
            {perms.functions.coord && (
              <div style={{ marginTop: 10, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button className="btn btn-primary btn-sm" disabled={saving} onClick={() => saveSection('coord', ['rfs', 'crs'], [])}>
                  Save Coordinator Fields
                </button>
                <button className="btn btn-sm" onClick={() => setShowCrDoc(true)}>
                  Upload CR Document (.docx) &amp; AI Check
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 2. MP — Product */}
      <div className="sec-card">
        {secHeader('mp', '2. MP — Product Assignment', '#f79009')}
        {openSecs.mp && (
          <div className="sec-body">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Tier</th>
                  <th>12NC</th>
                  <th>Part Name</th>
                  <th>Product</th>
                  <th>Close Status</th>
                </tr>
              </thead>
              <tbody>
                {data.parts.map((p) => (
                  <tr key={p.id}>
                    <td><span className={`badge ${p.tier === 'T2' ? 'b-purple' : 'b-blue'}`}>{p.tier}</span></td>
                    <td className="mono">{p.nc}</td>
                    <td>{p.name}</td>
                    <td>
                      <input
                        type="text"
                        disabled={!perms.functions.mp}
                        value={partDraft[String(p.id)]?.product || ''}
                        onChange={(e) => setPartField(p.id, 'product', e.target.value)}
                        placeholder={p.product_cands.join(' / ')}
                      />
                    </td>
                    <td>
                      <span className={`badge ${p.close.ok ? 'b-green' : 'b-gray'}`}>
                        {p.close.ok ? p.close.reason : 'Open'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {perms.functions.mp && (
              <div style={{ marginTop: 10 }}>
                <button className="btn btn-primary btn-sm" disabled={saving} onClick={() => saveSection('mp', [], ['product'])}>
                  Save Product
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 3. Buyer — Site Impact & Line-down */}
      <div className="sec-card">
        {secHeader('buyer', '3. Buyer — Site Impact & Line-down Dates', '#0086c9')}
        {openSecs.buyer && (
          <div className="sec-body">
            {perms.functions.buyer && data.parts.length > 1 && (
              <div className="toolbar" style={{ marginBottom: 8 }}>
                <span className="muted" style={{ fontSize: 12 }}>Bulk apply to all 12NCs:</span>
                <button className="btn btn-sm" onClick={() => bulkSetField(data.parts.map((p) => p.id), 'sz_imp', 'Y')}>SZ=Y</button>
                <button className="btn btn-sm" onClick={() => bulkSetField(data.parts.map((p) => p.id), 'sz_imp', 'N')}>SZ=N</button>
                <button className="btn btn-sm" onClick={() => bulkSetField(data.parts.map((p) => p.id), 'hfa_imp', 'N')}>HFA=N</button>
                <button className="btn btn-sm" onClick={() => bulkSetField(data.parts.map((p) => p.id), 'svc_imp', 'N')}>Svc=N</button>
              </div>
            )}
            <table className="data-table">
              <thead>
                <tr>
                  <th>12NC</th>
                  <th>SZ Impact</th>
                  <th>SZ Line-down</th>
                  <th>HFA Impact</th>
                  <th>HFA Line-down</th>
                  <th>Svc Impact</th>
                  <th>Svc Line-down</th>
                </tr>
              </thead>
              <tbody>
                {data.parts.map((p) => {
                  const d = partDraft[String(p.id)] || {}
                  const dis = !perms.functions.buyer
                  return (
                    <tr key={p.id}>
                      <td className="mono">{p.nc}</td>
                      <td>
                        <select disabled={dis} value={d.sz_imp || ''} onChange={(e) => setPartField(p.id, 'sz_imp', e.target.value)}>
                          <option value="">?</option><option value="Y">Y</option><option value="N">N</option>
                        </select>
                      </td>
                      <td>
                        <input type="date" disabled={dis || d.sz_imp === 'N'} value={d.sz_ld || ''} onChange={(e) => setPartField(p.id, 'sz_ld', e.target.value)} />
                      </td>
                      <td>
                        <select disabled={dis} value={d.hfa_imp || ''} onChange={(e) => setPartField(p.id, 'hfa_imp', e.target.value)}>
                          <option value="">?</option><option value="Y">Y</option><option value="N">N</option>
                        </select>
                      </td>
                      <td>
                        <input type="date" disabled={dis || d.hfa_imp === 'N'} value={d.hfa_ld || ''} onChange={(e) => setPartField(p.id, 'hfa_ld', e.target.value)} />
                      </td>
                      <td>
                        <select disabled={dis} value={d.svc_imp || ''} onChange={(e) => setPartField(p.id, 'svc_imp', e.target.value)}>
                          <option value="">?</option><option value="Y">Y</option><option value="N">N</option>
                        </select>
                      </td>
                      <td>
                        <input type="date" disabled={dis || d.svc_imp === 'N'} value={d.svc_ld || ''} onChange={(e) => setPartField(p.id, 'svc_ld', e.target.value)} />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {perms.functions.buyer && (
              <div style={{ marginTop: 10 }}>
                <button
                  className="btn btn-primary btn-sm"
                  disabled={saving}
                  onClick={() => saveSection('buyer', [], ['sz_imp', 'sz_ld', 'hfa_imp', 'hfa_ld', 'svc_imp', 'svc_ld'])}
                >
                  Save Site Impact &amp; Line-down
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 4. R&D — Redesign & Tier-2 */}
      <div className="sec-card">
        {secHeader('rd', '4. R&D — Redesign, Stage 1 & Tier-2 Structure', '#ef6820')}
        {openSecs.rd && (
          <div className="sec-body">
            <div className="grid-3" style={{ marginBottom: 10 }}>
              <div>
                <label className="field-label">Stage 1 Plan</label>
                <input
                  type="date"
                  style={{ width: '100%' }}
                  disabled={!perms.functions.rd}
                  value={childDraft.s1_plan || ''}
                  onChange={(e) => setChildDraft({ ...childDraft, s1_plan: e.target.value })}
                />
              </div>
              <div>
                <label className="field-label">Stage 1 Actual</label>
                <input
                  type="date"
                  style={{ width: '100%' }}
                  disabled={!perms.functions.rd}
                  value={childDraft.s1_act || ''}
                  onChange={(e) => setChildDraft({ ...childDraft, s1_act: e.target.value })}
                />
              </div>
              <div>
                <label className="field-label">Reason (required if changing existing Stage 1 Plan)</label>
                <input
                  type="text"
                  style={{ width: '100%' }}
                  disabled={!perms.functions.rd}
                  value={reasons.rd || ''}
                  onChange={(e) => setReasons({ ...reasons, rd: e.target.value })}
                  placeholder="Change reason (EN / 中文)"
                />
              </div>
            </div>

            {perms.functions.rd && (
              <div className="toolbar" style={{ marginBottom: 8 }}>
                <button className="btn btn-sm" onClick={() => setShowAddT2(true)}>+ Add Tier-2 12NC</button>
                <button className="btn btn-sm" onClick={() => bulkSetField(data.parts.map((p) => p.id), 'redesign', 'Y')}>All Redesign=Y</button>
                <button className="btn btn-sm" onClick={() => bulkSetField(data.parts.map((p) => p.id), 'redesign', 'N')}>All Redesign=N</button>
              </div>
            )}

            <table className="data-table">
              <thead>
                <tr>
                  <th>12NC</th>
                  <th>Tier</th>
                  <th>Used In (T2→T1)</th>
                  <th>Tier-2 Supplier</th>
                  <th>Redesign</th>
                  <th>Effective Redesign &amp; CR</th>
                </tr>
              </thead>
              <tbody>
                {data.parts.map((p) => {
                  const d = partDraft[String(p.id)] || {}
                  const dis = !perms.functions.rd
                  return (
                    <tr key={p.id}>
                      <td className="mono">{p.nc}</td>
                      <td>
                        <select disabled={dis} value={d.tier || 'T1'} onChange={(e) => setPartField(p.id, 'tier', e.target.value)}>
                          <option value="T1">T1</option>
                          <option value="T2">T2</option>
                        </select>
                      </td>
                      <td>
                        <input
                          type="text"
                          className="mono"
                          disabled={dis || d.tier !== 'T2'}
                          value={d.used_in || ''}
                          onChange={(e) => setPartField(p.id, 'used_in', e.target.value)}
                          placeholder="T1 12NC(s)"
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          disabled={dis || d.tier !== 'T2'}
                          value={d.t2_supplier || ''}
                          onChange={(e) => setPartField(p.id, 't2_supplier', e.target.value)}
                        />
                      </td>
                      <td>
                        <select disabled={dis} value={d.redesign || ''} onChange={(e) => setPartField(p.id, 'redesign', e.target.value)}>
                          <option value="">?</option><option value="Y">Y</option><option value="N">N</option>
                        </select>
                      </td>
                      <td>
                        <strong>{p.effective.redesign || '?'}</strong>
                        {p.effective.via_t2 && <span className="badge b-purple" style={{ marginLeft: 5 }}>via T2</span>}
                        <span className="mono muted" style={{ marginLeft: 8, fontSize: 11.5 }}>{p.cr.t}</span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {perms.functions.rd && (
              <div style={{ marginTop: 10 }}>
                <button
                  className="btn btn-primary btn-sm"
                  disabled={saving}
                  onClick={() => saveSection('rd', ['s1_plan', 's1_act'], ['tier', 'used_in', 't2_supplier', 'redesign'])}
                >
                  Save R&amp;D Section
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 5. SQE Tier-1 APQP */}
      <div className="sec-card">
        {secHeader('sqe', `5. SQE — Tier-1 APQP (${t1Parts.length} T1 part(s))`, '#7a5af8')}
        {openSecs.sqe && (
          <div className="sec-body">
            <datalist id="apqp-ref-list">
              {data.apqp_ref_suggestions.map((r) => <option key={r} value={r} />)}
            </datalist>
            <table className="data-table">
              <thead>
                <tr>
                  <th>12NC</th>
                  <th>APQP Needed</th>
                  <th>APQP Ref (New 12NC / PO)</th>
                  <th>Plan Date</th>
                  <th>Done Date</th>
                  <th>Effective (Group)</th>
                </tr>
              </thead>
              <tbody>
                {t1Parts.map((p) => {
                  const d = partDraft[String(p.id)] || {}
                  const dis = !perms.functions.sqe
                  return (
                    <tr key={p.id}>
                      <td className="mono">{p.nc}</td>
                      <td>
                        <select disabled={dis} value={d.apqp || ''} onChange={(e) => setPartField(p.id, 'apqp', e.target.value)}>
                          <option value="">?</option><option value="Y">Y</option><option value="N">N</option>
                        </select>
                      </td>
                      <td>
                        <input
                          type="text"
                          list="apqp-ref-list"
                          className="mono"
                          disabled={dis}
                          value={d.apqp_ref || ''}
                          onChange={(e) => setPartField(p.id, 'apqp_ref', e.target.value)}
                        />
                      </td>
                      <td>
                        <input type="date" disabled={dis} value={d.apqp_plan || ''} onChange={(e) => setPartField(p.id, 'apqp_plan', e.target.value)} />
                      </td>
                      <td>
                        <input type="date" disabled={dis} value={d.apqp_done || ''} onChange={(e) => setPartField(p.id, 'apqp_done', e.target.value)} />
                      </td>
                      <td className="mono" style={{ fontSize: 11.5 }}>
                        {p.effective.group ? `Group ${p.effective.group.ref} (${p.effective.group.count}): ` : ''}
                        {p.effective.done ? `Done ${p.effective.done}` : p.effective.plan ? `Plan ${p.effective.plan}` : '—'}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {perms.functions.sqe && (
              <div className="toolbar" style={{ marginTop: 10, marginBottom: 0 }}>
                <input
                  type="text"
                  style={{ width: 320 }}
                  value={reasons.sqe || ''}
                  onChange={(e) => setReasons({ ...reasons, sqe: e.target.value })}
                  placeholder="Reason (required if changing existing APQP Plan)"
                />
                <button
                  className="btn btn-primary btn-sm"
                  disabled={saving}
                  onClick={() => saveSection('sqe', [], ['apqp', 'apqp_ref', 'apqp_plan', 'apqp_done'], t1Parts.map((p) => p.id))}
                >
                  Save Tier-1 APQP
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 6. SQE Tier-2 APQP */}
      {t2Parts.length > 0 && (
        <div className="sec-card">
          {secHeader('sqe2', `6. SQE Tier-2 — Tier-2 APQP (${t2Parts.length} T2 part(s))`, '#c026d3')}
          {openSecs.sqe2 && (
            <div className="sec-body">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>T2 12NC</th>
                    <th>APQP</th>
                    <th>APQP PO</th>
                    <th>Plan</th>
                    <th>Done</th>
                  </tr>
                </thead>
                <tbody>
                  {t2Parts.map((p) => {
                    const d = partDraft[String(p.id)] || {}
                    const dis = !perms.functions.sqe2
                    return (
                      <tr key={p.id}>
                        <td className="mono">{p.nc}</td>
                        <td>
                          <select disabled={dis} value={d.apqp || ''} onChange={(e) => setPartField(p.id, 'apqp', e.target.value)}>
                            <option value="">?</option><option value="Y">Y</option><option value="N">N</option>
                          </select>
                        </td>
                        <td>
                          <input type="text" className="mono" disabled={dis} value={d.apqp_po || ''} onChange={(e) => setPartField(p.id, 'apqp_po', e.target.value)} />
                        </td>
                        <td>
                          <input type="date" disabled={dis} value={d.apqp_plan || ''} onChange={(e) => setPartField(p.id, 'apqp_plan', e.target.value)} />
                        </td>
                        <td>
                          <input type="date" disabled={dis} value={d.apqp_done || ''} onChange={(e) => setPartField(p.id, 'apqp_done', e.target.value)} />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
              {perms.functions.sqe2 && (
                <div className="toolbar" style={{ marginTop: 10, marginBottom: 0 }}>
                  <input
                    type="text"
                    style={{ width: 320 }}
                    value={reasons.sqe2 || ''}
                    onChange={(e) => setReasons({ ...reasons, sqe2: e.target.value })}
                    placeholder="Reason (required if changing existing T2 APQP Plan)"
                  />
                  <button
                    className="btn btn-primary btn-sm"
                    disabled={saving}
                    onClick={() => saveSection('sqe2', [], ['apqp', 'apqp_po', 'apqp_plan', 'apqp_done'], t2Parts.map((p) => p.id))}
                  >
                    Save Tier-2 APQP
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* 7. Procurement — New L/T & ECN */}
      <div className="sec-card">
        {secHeader('ppm', '7. Procurement — New Material L/T & ECN', '#e6a23c')}
        {openSecs.ppm && (
          <div className="sec-body">
            <table className="data-table">
              <thead>
                <tr>
                  <th>12NC</th>
                  <th>New 12NC (Trackmaker)</th>
                  <th>New L/T (days)</th>
                  <th>ECN</th>
                </tr>
              </thead>
              <tbody>
                {data.parts.map((p) => {
                  const d = partDraft[String(p.id)] || {}
                  const dis = !perms.functions.ppm
                  return (
                    <tr key={p.id}>
                      <td className="mono">{p.nc}</td>
                      <td className="mono">{p.new_nc || '—'}</td>
                      <td>
                        <input
                          type="number"
                          min={0}
                          style={{ width: 100 }}
                          disabled={dis}
                          value={d.new_lt || ''}
                          onChange={(e) => setPartField(p.id, 'new_lt', e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          className="mono"
                          disabled={dis}
                          value={d.ecn || ''}
                          onChange={(e) => setPartField(p.id, 'ecn', e.target.value)}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {perms.functions.ppm && (
              <div style={{ marginTop: 10 }}>
                <button className="btn btn-primary btn-sm" disabled={saving} onClick={() => saveSection('ppm', [], ['new_lt', 'ecn'])}>
                  Save Procurement Fields
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 8. ECO — Per-12NC Cut-in (P1-6) */}
      <div className="sec-card">
        {secHeader('eco', '8. ECO — Per-12NC Production Cut-in (Stage 2)', '#2e90fa')}
        {openSecs.eco && (
          <div className="sec-body">
            {perms.functions.eco && data.parts.length > 0 && (
              <div className="toolbar" style={{ marginBottom: 8 }}>
                <span className="muted" style={{ fontSize: 12 }}>Batch fill all 12NCs:</span>
                <input type="date" value={ecoBatchPlan} onChange={(e) => setEcoBatchPlan(e.target.value)} />
                <button className="btn btn-sm" disabled={!ecoBatchPlan} onClick={() => bulkSetField(data.parts.map((p) => p.id), 'cut_plan', ecoBatchPlan)}>
                  Fill Plan
                </button>
                <input type="date" value={ecoBatchAct} onChange={(e) => setEcoBatchAct(e.target.value)} />
                <button className="btn btn-sm" disabled={!ecoBatchAct} onClick={() => bulkSetField(data.parts.map((p) => p.id), 'cut_act', ecoBatchAct)}>
                  Fill Actual
                </button>
              </div>
            )}
            <table className="data-table">
              <thead>
                <tr>
                  <th>12NC</th>
                  <th>Line-down</th>
                  <th>Cut-in Plan</th>
                  <th>Cut-in Actual (closes ②)</th>
                  <th>Effective Cut-in &amp; Gap</th>
                  <th>Close Status</th>
                </tr>
              </thead>
              <tbody>
                {data.parts.map((p) => {
                  const d = partDraft[String(p.id)] || {}
                  const dis = !perms.functions.eco
                  return (
                    <tr key={p.id} className={p.gap ? 'row-danger' : ''}>
                      <td className="mono">{p.nc}</td>
                      <td className="mono">{p.line_down || '—'}</td>
                      <td>
                        <input
                          type="date"
                          disabled={dis}
                          value={d.cut_plan || ''}
                          onChange={(e) => setPartField(p.id, 'cut_plan', e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          type="date"
                          disabled={dis}
                          value={d.cut_act || ''}
                          onChange={(e) => setPartField(p.id, 'cut_act', e.target.value)}
                        />
                      </td>
                      <td className="mono" style={{ fontSize: 11.5 }}>
                        {p.cut_in?.d || '—'} {p.cut_in?.t ? `(${p.cut_in.t})` : ''}
                        {p.gap && <span className="badge b-red" style={{ marginLeft: 6 }}>GAP</span>}
                      </td>
                      <td>
                        <span className={`badge ${p.close.ok ? 'b-green' : 'b-gray'}`}>
                          {p.close.ok ? p.close.reason : 'Open'}
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {perms.functions.eco && (
              <div className="toolbar" style={{ marginTop: 10, marginBottom: 0 }}>
                <input
                  type="text"
                  style={{ width: 320 }}
                  value={reasons.eco || ''}
                  onChange={(e) => setReasons({ ...reasons, eco: e.target.value })}
                  placeholder="Reason (required if changing existing Cut-in Plan)"
                />
                <button className="btn btn-primary btn-sm" disabled={saving} onClick={() => saveSection('eco', [], ['cut_plan', 'cut_act'])}>
                  Save ECO Cut-in (Per 12NC)
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 9. Service */}
      <div className="sec-card">
        {secHeader('svc', '9. Service — SPS Buy Part Number', '#0e9384')}
        {openSecs.svc && (
          <div className="sec-body">
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input
                type="text"
                className="mono"
                style={{ width: 280 }}
                disabled={!perms.functions.svc}
                value={childDraft.sps_buy_part_number || ''}
                onChange={(e) => setChildDraft({ ...childDraft, sps_buy_part_number: e.target.value })}
                placeholder="SPS buy part number"
              />
              {perms.functions.svc && (
                <button className="btn btn-primary btn-sm" disabled={saving} onClick={() => saveSection('svc', ['sps_buy_part_number'], [])}>
                  Save Service Field
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Remarks, Parent Status, and Change Log */}
      <div className="grid-2" style={{ marginTop: 14 }}>
        <div className="card">
          <div className="card-header"><h3 className="card-title">Remarks &amp; Parent Status (EN / 中文)</h3></div>
          <div className="card-body">
            {perms.remark && (
              <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}>
                <input
                  type="text"
                  style={{ flex: 1 }}
                  value={remarkText}
                  onChange={(e) => setRemarkText(e.target.value)}
                  placeholder="Add remark on this SICR (supports 中文)..."
                />
                <button className="btn btn-primary btn-sm" disabled={saving} onClick={addRemark}>Add Remark</button>
              </div>
            )}
            <pre
              style={{
                background: 'var(--surface-subtle)',
                border: '1px solid var(--border)',
                borderRadius: 6,
                padding: 10,
                whiteSpace: 'pre-wrap',
                fontFamily: 'inherit',
                fontSize: 12,
                maxHeight: 220,
                overflowY: 'auto',
                margin: 0,
              }}
            >
              {data.comments || 'No remarks yet.'}
            </pre>

            <div style={{ marginTop: 12 }}>
              <div style={{ fontWeight: 600, fontSize: 12, marginBottom: 6 }}>Parent-Level Status ({data.parent_uid})</div>
              {perms.remark && (
                <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
                  <input
                    type="text"
                    style={{ flex: 1 }}
                    value={parentStatusText}
                    onChange={(e) => setParentStatusText(e.target.value)}
                    placeholder="Add executive status for parent SICR..."
                  />
                  <button className="btn btn-sm" disabled={saving} onClick={addParentStatus}>Post</button>
                </div>
              )}
              {data.parent_statuses.map((ps) => (
                <div key={ps.id} style={{ fontSize: 12, padding: '5px 0', borderBottom: '1px solid #f2f4f7' }}>
                  <span className="muted">{ps.ts} · {ps.user}:</span> {ps.text}
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-header"><h3 className="card-title">QMS Audit Change Log ({data.changelogs.length})</h3></div>
          <div className="card-body" style={{ padding: 0 }}>
            <div style={{ maxHeight: 340, overflowY: 'auto' }}>
              <table className="data-table">
                <thead>
                  <tr><th>When</th><th>Who</th><th>Field</th><th>Change</th><th>Reason</th></tr>
                </thead>
                <tbody>
                  {data.changelogs.length === 0 ? (
                    <tr><td colSpan={5} className="empty-state">No changes logged yet.</td></tr>
                  ) : (
                    data.changelogs.map((cl) => (
                      <tr key={cl.id}>
                        <td className="mono" style={{ fontSize: 11 }}>{cl.ts}</td>
                        <td>{cl.user}</td>
                        <td>{cl.field}</td>
                        <td style={{ fontSize: 11.5 }}>{cl.old || '∅'} → <strong>{cl.new || '∅'}</strong></td>
                        <td>{cl.reason || '—'}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      {/* Add Tier-2 Modal */}
      {showAddT2 && (
        <div className="modal-backdrop" onClick={() => setShowAddT2(false)}>
          <div className="modal-box" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3 className="card-title">Add Tier-2 12NC</h3>
              <button className="btn btn-sm" onClick={() => setShowAddT2(false)}>Close</button>
            </div>
            <div className="modal-body">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div>
                  <label className="field-label">Tier-2 12NC *</label>
                  <input type="text" className="mono" style={{ width: '100%' }} value={t2Form.nc} onChange={(e) => setT2Form({ ...t2Form, nc: e.target.value })} />
                </div>
                <div>
                  <label className="field-label">Part Description</label>
                  <input type="text" style={{ width: '100%' }} value={t2Form.name} onChange={(e) => setT2Form({ ...t2Form, name: e.target.value })} />
                </div>
                <div>
                  <label className="field-label">Used In (Tier-1 12NCs)</label>
                  <input type="text" className="mono" style={{ width: '100%' }} value={t2Form.used_in} onChange={(e) => setT2Form({ ...t2Form, used_in: e.target.value })} />
                </div>
                <div>
                  <label className="field-label">Tier-2 Supplier</label>
                  <input type="text" style={{ width: '100%' }} value={t2Form.t2_supplier} onChange={(e) => setT2Form({ ...t2Form, t2_supplier: e.target.value })} />
                </div>
              </div>
            </div>
            <div className="modal-foot">
              <button className="btn" onClick={() => setShowAddT2(false)}>Cancel</button>
              <button className="btn btn-primary" disabled={saving} onClick={handleAddT2}>Add Tier-2</button>
            </div>
          </div>
        </div>
      )}

      {/* Close SICR Modal */}
      {showClose && (
        <div className="modal-backdrop" onClick={() => setShowClose(false)}>
          <div className="modal-box" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3 className="card-title">Close SICR {data.id}</h3>
              <button className="btn btn-sm" onClick={() => setShowClose(false)}>Close</button>
            </div>
            <div className="modal-body">
              {data.computed.all_ready ? (
                <div className="alert alert-ok">All {data.computed.part_count} 12NC(s) meet close criteria.</div>
              ) : (
                <div className="alert alert-warn">
                  Only {data.computed.ready_count}/{data.computed.part_count} 12NC(s) meet close criteria. An override reason is required.
                </div>
              )}
              <label className="field-label">Close / Override Reason {data.computed.all_ready ? '(optional)' : '*'}</label>
              <textarea rows={3} style={{ width: '100%' }} value={closeReason} onChange={(e) => setCloseReason(e.target.value)} />
            </div>
            <div className="modal-foot">
              <button className="btn" onClick={() => setShowClose(false)}>Cancel</button>
              <button className="btn btn-primary" disabled={saving} onClick={handleCloseSicr}>Confirm Close</button>
            </div>
          </div>
        </div>
      )}

      {showCrDoc && (
        <CrDocModal
          initialCrId={data.crs[0] || ''}
          initialSicrId={data.id}
          canEditConfirm={perms.functions.coord}
          onClose={() => setShowCrDoc(false)}
          onChanged={() => void load()}
          notify={notify}
        />
      )}
    </div>
  )
}
