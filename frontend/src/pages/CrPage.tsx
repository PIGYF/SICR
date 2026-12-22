import React, { useEffect, useState } from 'react'
import { apiGet, apiPut } from '../api'
import { CrDocModal } from '../components/CrDocModal'

interface CrNodeState {
  plan: string | null
  act: string | null
  src: string | null
  overdue: boolean
}

interface CrDocSummary {
  doc_id: number
  version: number
  filename: string
  ai_status: string
  ai_summary: string
  covered: number
  total: number
  missing: number
  mentioned: number
}

interface CrRow {
  id: string
  wc_desc: string
  wc_status: string
  ncs_wc: string[]
  current_node: string
  nodes: Record<string, CrNodeState>
  linked_sicrs: string[]
  doc_summary?: CrDocSummary | null
}

interface CrResp {
  nodes: string[]
  can_edit: boolean
  can_upload_doc?: boolean
  ai_configured?: boolean
  ai_model?: string
  wc_import_log: string | null
  crs: CrRow[]
  checks: {
    redesign_without_wc_cr: { sicr_id: string; nc: string; name: string; status_text: string }[]
    wc_cr_nc_not_in_open_sicr: { cr_id: string; nc: string; wc_desc: string }[]
    new_nc_not_in_linked_cr: { sicr_id: string; nc: string; new_nc: string; cr: string }[]
    total_issues: number
  }
}

interface Props {
  onOpenSicr: (id: string) => void
  notify: (msg: string, isErr?: boolean) => void
}

export function CrPage({ onOpenSicr, notify }: Props) {
  const [data, setData] = useState<CrResp | null>(null)
  const [q, setQ] = useState('')
  const [showChecks, setShowChecks] = useState(false)
  const [editing, setEditing] = useState<CrRow | null>(null)
  const [draft, setDraft] = useState<Record<string, { plan: string; act: string }>>({})
  const [docCrId, setDocCrId] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  async function load() {
    try {
      const qs = q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''
      setData(await apiGet<CrResp>(`/crs${qs}`))
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  useEffect(() => {
    const t = setTimeout(() => void load(), 150)
    return () => clearTimeout(t)
  }, [q])

  function startEdit(cr: CrRow) {
    setEditing(cr)
    const d: Record<string, { plan: string; act: string }> = {}
    for (const n of data?.nodes || []) {
      d[n] = { plan: cr.nodes[n]?.plan || '', act: cr.nodes[n]?.act || '' }
    }
    setDraft(d)
  }

  async function saveNodes() {
    if (!editing) return
    setSaving(true)
    try {
      await apiPut(`/crs/${encodeURIComponent(editing.id)}/nodes`, { nodes: draft })
      notify(`Updated CR ${editing.id} nodes`)
      setEditing(null)
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  const checks = data?.checks

  return (
    <div>
      <div className="toolbar">
        <input
          type="text"
          style={{ width: 280 }}
          placeholder="Search CR, 12NC, SICR, description..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <button
          className={`btn btn-sm ${showChecks ? 'btn-primary' : ''}`}
          onClick={() => setShowChecks(!showChecks)}
        >
          3-Way CR ↔ SICR Check ({checks?.total_issues ?? 0} issues)
        </button>
        {data?.can_upload_doc && (
          <button className="btn btn-sm btn-primary" onClick={() => setDocCrId('')}>
            Upload CR Document (.docx)
          </button>
        )}
        <div style={{ flex: 1 }} />
        {data?.ai_configured ? (
          <span className="badge b-green">AI Check: {data.ai_model}</span>
        ) : (
          <span className="badge b-gray">AI Check: Rule-only fallback</span>
        )}
        {data?.wc_import_log && (
          <span className="muted" style={{ fontSize: 12 }}>Windchill: {data.wc_import_log}</span>
        )}
      </div>

      {showChecks && checks && (
        <div className="card" style={{ marginBottom: 14 }}>
          <div className="card-header"><h3 className="card-title">3-Way CR ↔ SICR Integrity Check</h3></div>
          <div className="card-body">
            <div className="grid-3">
              <div>
                <strong>1. Redesign=Y without Windchill CR ({checks.redesign_without_wc_cr.length})</strong>
                <div style={{ maxHeight: 200, overflowY: 'auto', marginTop: 6 }}>
                  {checks.redesign_without_wc_cr.map((x, i) => (
                    <div key={i} style={{ fontSize: 12, padding: '3px 0' }}>
                      <button className="link-btn mono" onClick={() => onOpenSicr(x.sicr_id)}>{x.sicr_id}</button>
                      {' · '}<span className="mono">{x.nc}</span> <span className="muted">({x.status_text})</span>
                    </div>
                  ))}
                  {!checks.redesign_without_wc_cr.length && <div className="muted">None</div>}
                </div>
              </div>
              <div>
                <strong>2. WC CR 12NC not in Open SICR ({checks.wc_cr_nc_not_in_open_sicr.length})</strong>
                <div style={{ maxHeight: 200, overflowY: 'auto', marginTop: 6 }}>
                  {checks.wc_cr_nc_not_in_open_sicr.map((x, i) => (
                    <div key={i} style={{ fontSize: 12, padding: '3px 0' }}>
                      <span className="mono">{x.cr_id}</span> · <span className="mono">{x.nc}</span>
                    </div>
                  ))}
                  {!checks.wc_cr_nc_not_in_open_sicr.length && <div className="muted">None</div>}
                </div>
              </div>
              <div>
                <strong>3. Trackmaker New 12NC not in CR ({checks.new_nc_not_in_linked_cr.length})</strong>
                <div style={{ maxHeight: 200, overflowY: 'auto', marginTop: 6 }}>
                  {checks.new_nc_not_in_linked_cr.map((x, i) => (
                    <div key={i} style={{ fontSize: 12, padding: '3px 0' }}>
                      <button className="link-btn mono" onClick={() => onOpenSicr(x.sicr_id)}>{x.sicr_id}</button>
                      {' · '}New <span className="mono">{x.new_nc}</span>
                    </div>
                  ))}
                  {!checks.new_nc_not_in_linked_cr.length && <div className="muted">None</div>}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>CR Number</th>
              <th>CR Doc Coverage</th>
              <th>Current Node</th>
              <th>Linked SICRs</th>
              {(data?.nodes || []).map((n) => <th key={n}>{n}</th>)}
              {data?.can_edit && <th>Action</th>}
            </tr>
          </thead>
          <tbody>
            {!data?.crs.length ? (
              <tr><td colSpan={11} className="empty-state">No CR records yet. Import SICR.xlsx or Windchill CR export.</td></tr>
            ) : (
              data.crs.map((cr) => (
                <tr key={cr.id}>
                  <td>
                    <div className="mono" style={{ fontWeight: 700 }}>{cr.id}</div>
                    {cr.wc_desc && <div className="muted" style={{ fontSize: 11, maxWidth: 200 }}>{cr.wc_desc}</div>}
                  </td>
                  <td>
                    {cr.doc_summary ? (
                      <button className="link-btn" style={{ textAlign: 'left' }} onClick={() => setDocCrId(cr.id)}>
                        <span className={`badge ${cr.doc_summary.missing > 0 ? 'b-red' : cr.doc_summary.mentioned > 0 ? 'b-amber' : 'b-green'}`}>
                          v{cr.doc_summary.version} · {cr.doc_summary.covered}/{cr.doc_summary.total}
                        </span>
                        {cr.doc_summary.missing > 0 && <div className="muted" style={{ fontSize: 11 }}>{cr.doc_summary.missing} missing</div>}
                      </button>
                    ) : (
                      <button className="link-btn muted" style={{ fontSize: 11.5 }} onClick={() => setDocCrId(cr.id)}>
                        CR doc not uploaded
                      </button>
                    )}
                  </td>
                  <td><span className="badge b-blue">{cr.current_node}</span></td>
                  <td>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                      {cr.linked_sicrs.map((sid) => (
                        <button key={sid} className="link-btn mono" style={{ fontSize: 11 }} onClick={() => onOpenSicr(sid)}>
                          {sid}
                        </button>
                      ))}
                    </div>
                  </td>
                  {(data.nodes || []).map((n) => {
                    const st = cr.nodes[n]
                    return (
                      <td key={n} className="mono" style={{ fontSize: 11 }}>
                        {st?.act ? (
                          <span className="badge b-green">{st.act}</span>
                        ) : st?.plan ? (
                          <span className={`badge ${st.overdue ? 'b-red' : 'b-gray'}`}>{st.plan}</span>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                    )
                  })}
                  {data.can_edit && (
                    <td>
                      <button className="btn btn-sm" onClick={() => startEdit(cr)}>Edit</button>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {editing && (
        <div className="modal-backdrop" onClick={() => setEditing(null)}>
          <div className="modal-box" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3 className="card-title">Edit 7-Node Dates — {editing.id}</h3>
              <button className="btn btn-sm" onClick={() => setEditing(null)}>Close</button>
            </div>
            <div className="modal-body">
              <table className="data-table">
                <thead>
                  <tr><th>Node</th><th>Plan Date</th><th>Actual Date</th></tr>
                </thead>
                <tbody>
                  {(data?.nodes || []).map((n) => (
                    <tr key={n}>
                      <td><strong>{n}</strong></td>
                      <td>
                        <input
                          type="date"
                          value={draft[n]?.plan || ''}
                          onChange={(e) => setDraft({ ...draft, [n]: { ...draft[n], plan: e.target.value } })}
                        />
                      </td>
                      <td>
                        <input
                          type="date"
                          value={draft[n]?.act || ''}
                          onChange={(e) => setDraft({ ...draft, [n]: { ...draft[n], act: e.target.value } })}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="modal-foot">
              <button className="btn" onClick={() => setEditing(null)}>Cancel</button>
              <button className="btn btn-primary" disabled={saving} onClick={saveNodes}>Save Nodes</button>
            </div>
          </div>
        </div>
      )}
      {docCrId !== null && (
        <CrDocModal
          initialCrId={docCrId}
          canEditConfirm={!!data?.can_upload_doc}
          onClose={() => setDocCrId(null)}
          onChanged={() => void load()}
          notify={notify}
        />
      )}
    </div>
  )
}
