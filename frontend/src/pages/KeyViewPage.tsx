import React, { useEffect, useState } from 'react'
import { apiGet, apiUrl } from '../api'
import { CoverageBadge, PriorityBadge, StageBadge, StatusStatementBadge } from '../components/Badges'
import type { KeyViewResponse, KeyViewRow } from '../types'

interface Props {
  onOpenSicr: (id: string) => void
  notify: (msg: string, isErr?: boolean) => void
}

export function KeyViewPage({ onOpenSicr, notify }: Props) {
  const [data, setData] = useState<KeyViewResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [q, setQ] = useState('')
  const [priority, setPriority] = useState('')
  const [category, setCategory] = useState('')
  const [statusStmt, setStatusStmt] = useState('')
  const [gapOnly, setGapOnly] = useState(false)
  const [includeClosed, setIncludeClosed] = useState(false)
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})

  function buildQuery() {
    const p = new URLSearchParams()
    if (q.trim()) p.set('q', q.trim())
    if (priority) p.set('priority', priority)
    if (category) p.set('category', category)
    if (statusStmt) p.set('status_statement', statusStmt)
    if (gapOnly) p.set('gap_only', 'true')
    if (includeClosed) p.set('include_closed', 'true')
    return p.toString()
  }

  async function load() {
    setLoading(true)
    try {
      const qs = buildQuery()
      const res = await apiGet<KeyViewResponse>(`/key-view${qs ? '?' + qs : ''}`)
      setData(res)
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    const t = setTimeout(() => {
      void load()
    }, 150)
    return () => clearTimeout(t)
  }, [q, priority, category, statusStmt, gapOnly, includeClosed])

  function clearFilters() {
    setQ('')
    setPriority('')
    setCategory('')
    setStatusStmt('')
    setGapOnly(false)
  }

  function toggleExpand(uid: string) {
    setExpanded((prev) => ({ ...prev, [uid]: !prev[uid] }))
  }

  const kpis = data?.kpis

  return (
    <div>
      {/* KPI Filter Cards */}
      <div className="kpi-grid">
        <button
          className={`kpi-card ${!priority && !gapOnly && !statusStmt ? 'active' : ''}`}
          onClick={() => {
            setPriority('')
            setGapOnly(false)
            setStatusStmt('')
          }}
        >
          <div className="kpi-label">Open Parent SICRs</div>
          <div className="kpi-value">{kpis?.open_parents ?? '—'}</div>
          <div className="kpi-sub">Click to show all</div>
        </button>

        <button
          className={`kpi-card ${priority === 'Critical' ? 'active' : ''}`}
          onClick={() => {
            setPriority(priority === 'Critical' ? '' : 'Critical')
            setGapOnly(false)
            setStatusStmt('')
          }}
        >
          <div className="kpi-label">Critical (&lt; 1M)</div>
          <div className="kpi-value" style={{ color: 'var(--danger)' }}>{kpis?.critical ?? '—'}</div>
          <div className="kpi-sub">Line-down within 1 month</div>
        </button>

        <button
          className={`kpi-card ${priority === 'High' ? 'active' : ''}`}
          onClick={() => {
            setPriority(priority === 'High' ? '' : 'High')
            setGapOnly(false)
            setStatusStmt('')
          }}
        >
          <div className="kpi-label">High (1–3M)</div>
          <div className="kpi-value" style={{ color: 'var(--warn)' }}>{kpis?.high ?? '—'}</div>
          <div className="kpi-sub">Line-down in 1–3 months</div>
        </button>

        <button
          className={`kpi-card ${gapOnly ? 'active' : ''}`}
          onClick={() => {
            setGapOnly(!gapOnly)
            setPriority('')
            setStatusStmt('')
          }}
        >
          <div className="kpi-label">Cut-in &gt; Line-down Gap</div>
          <div className="kpi-value" style={{ color: 'var(--danger)' }}>{kpis?.gap ?? '—'}</div>
          <div className="kpi-sub">Supply shortage risk</div>
        </button>

        <button
          className={`kpi-card ${statusStmt === 'risky_delayed' ? 'active' : ''}`}
          onClick={() => {
            setStatusStmt(statusStmt === 'risky_delayed' ? '' : 'risky_delayed')
            setPriority('')
            setGapOnly(false)
          }}
        >
          <div className="kpi-label">Risky / Delayed</div>
          <div className="kpi-value" style={{ color: 'var(--warn)' }}>{kpis?.risky_delayed ?? '—'}</div>
          <div className="kpi-sub">Filters both Risky &amp; Delayed</div>
        </button>
      </div>

      {/* Filter Toolbar */}
      <div className="toolbar">
        <input
          type="text"
          style={{ width: 290 }}
          placeholder="Search SICR, 12NC, supplier, CR, remark (EN/中文)..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select value={priority} onChange={(e) => setPriority(e.target.value)}>
          <option value="">All Priorities</option>
          {['Critical', 'High', 'Medium', 'Low', 'Checking', 'No impact'].map((p) => (
            <option key={p} value={p}>{p}</option>
          ))}
        </select>
        <select value={category} onChange={(e) => setCategory(e.target.value)}>
          <option value="">All Categories</option>
          {(data?.categories || []).map((c) => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>
        <select value={statusStmt} onChange={(e) => setStatusStmt(e.target.value)}>
          <option value="">All Status Statements</option>
          <option value="risky_delayed">Risky / Delayed (Both)</option>
          {(data?.status_statements || []).map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12.5 }}>
          <input type="checkbox" checked={gapOnly} onChange={(e) => setGapOnly(e.target.checked)} />
          Gap only
        </label>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12.5 }}>
          <input type="checkbox" checked={includeClosed} onChange={(e) => setIncludeClosed(e.target.checked)} />
          Include closed
        </label>
        {(q || priority || category || statusStmt || gapOnly) && (
          <button className="btn btn-sm" onClick={clearFilters}>Reset</button>
        )}
        <div style={{ flex: 1 }} />
        <span className="muted" style={{ fontSize: 12 }}>
          Showing <strong>{data?.total ?? 0}</strong> parent SICR(s)
        </span>
        <a
          className="btn btn-sm"
          style={{ textDecoration: 'none' }}
          href={apiUrl(`/key-view/export${buildQuery() ? '?' + buildQuery() : ''}`)}
        >
          Export CSV
        </a>
      </div>

      {/* Main Parent-Grouped Table */}
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th style={{ width: 28 }} />
              <th>Priority</th>
              <th>Parent SICR &amp; Children</th>
              <th>Supplier / Category</th>
              <th>Line-down &amp; Coverage</th>
              <th>Progress &amp; Status</th>
              <th>Redesign / CR</th>
              <th>APQP</th>
              <th>Cut-in</th>
              <th>Latest Remark</th>
            </tr>
          </thead>
          <tbody>
            {loading && !data ? (
              <tr><td colSpan={10} className="empty-state">Loading Key View...</td></tr>
            ) : !data?.rows.length ? (
              <tr><td colSpan={10} className="empty-state">No SICRs match current filters. Import SICR.xlsx or clear filters.</td></tr>
            ) : (
              data.rows.map((row: KeyViewRow) => {
                const isOpen = !!expanded[row.uid]
                const latest = row.remarks[0]
                return (
                  <React.Fragment key={row.uid}>
                    <tr className={row.has_gap ? 'row-danger' : ''}>
                      <td>
                        <button
                          className="btn btn-sm"
                          style={{ padding: '1px 5px', fontSize: 11 }}
                          onClick={() => toggleExpand(row.uid)}
                          title="Expand 12NC parts & remarks"
                        >
                          {isOpen ? '−' : '+'}
                        </button>
                      </td>
                      <td>
                        <PriorityBadge value={row.priority} />
                        {row.has_gap && <div style={{ marginTop: 4 }}><span className="badge b-red">GAP</span></div>}
                      </td>
                      <td>
                        <div className="mono" style={{ fontWeight: 700 }}>{row.uid}</div>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 4 }}>
                          {row.children.map((ch) => (
                            <button
                              key={ch.id}
                              className="link-btn mono"
                              style={{
                                fontSize: 11.5,
                                background: '#eff4ff',
                                padding: '1px 6px',
                                borderRadius: 4,
                              }}
                              onClick={() => onOpenSicr(ch.id)}
                              title={`Open ${ch.id} (${ch.stage})`}
                            >
                              {ch.suffix || ch.id}
                            </button>
                          ))}
                        </div>
                        {row.hit_ncs.length > 0 && (
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 3, marginTop: 4 }}>
                            {row.hit_ncs.map((nc) => (
                              <span key={nc} className="badge b-hit mono">{nc}</span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{row.supplier || '—'}</div>
                        <div className="muted" style={{ fontSize: 11.5 }}>{row.category}</div>
                        {row.products.length > 0 && (
                          <div className="muted" style={{ fontSize: 11 }}>Prod: {row.products.join(', ')}</div>
                        )}
                      </td>
                      <td>
                        <div className="mono" style={{ fontWeight: 600 }}>
                          {row.line_down || '—'}
                          {row.line_down_site ? <span className="muted"> ({row.line_down_site})</span> : null}
                        </div>
                        <div style={{ marginTop: 3 }}>
                          <CoverageBadge value={row.coverage} />
                        </div>
                      </td>
                      <td>
                        <div><StageBadge value={row.stage} /></div>
                        <div style={{ marginTop: 4 }}><StatusStatementBadge value={row.status_statement} /></div>
                        {row.children[0]?.action_owner && (
                          <div className="muted" style={{ fontSize: 11, marginTop: 3 }}>
                            Owner: {row.children[0].action_owner}
                          </div>
                        )}
                      </td>
                      <td>
                        <div>
                          {row.redesign.needed === 'Y' ? (
                            <span className="badge b-amber">Yes</span>
                          ) : row.redesign.needed === 'N' ? (
                            <span className="badge b-gray">No</span>
                          ) : (
                            <span className="muted">TBD</span>
                          )}
                          {row.redesign.date && (
                            <span className="mono" style={{ marginLeft: 5, fontSize: 11.5 }}>
                              {row.redesign.date}{row.redesign.is_actual ? ' ✓' : ''}
                            </span>
                          )}
                        </div>
                        {row.redesign.crs.length > 0 && (
                          <div className="mono muted" style={{ fontSize: 11, marginTop: 3 }}>
                            {row.redesign.crs.join(', ')}
                          </div>
                        )}
                        {row.cr_doc_status && row.cr_doc_status.length > 0 && (
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 3, marginTop: 3 }}>
                            {row.cr_doc_status.map((ds) =>
                              ds.doc_uploaded ? (
                                <span
                                  key={ds.cr_id}
                                  className={`badge ${ds.missing > 0 ? 'b-red' : ds.mentioned > 0 ? 'b-amber' : 'b-green'} mono`}
                                  style={{ fontSize: 10 }}
                                >
                                  {ds.cr_id} · {ds.covered}/{ds.total}
                                </span>
                              ) : (
                                <span key={ds.cr_id} className="badge b-gray" style={{ fontSize: 10 }}>
                                  {ds.cr_id}: doc not uploaded
                                </span>
                              )
                            )}
                          </div>
                        )}
                      </td>
                      <td>
                        {row.apqp.needed === 'Y' ? (
                          <div>
                            <span className="badge b-purple">Yes</span>
                            {row.apqp.date && (
                              <div className="mono" style={{ fontSize: 11.5, marginTop: 3 }}>
                                {row.apqp.date}{row.apqp.is_actual ? ' ✓' : ''}
                              </div>
                            )}
                          </div>
                        ) : row.apqp.needed === 'N' ? (
                          <span className="badge b-gray">No</span>
                        ) : (
                          <span className="muted">TBD</span>
                        )}
                      </td>
                      <td>
                        <div className="mono" style={{ fontWeight: 600 }}>
                          {row.cut_in.date || '—'}
                        </div>
                        {row.cut_in.type && (
                          <div className="muted" style={{ fontSize: 11 }}>{row.cut_in.type}</div>
                        )}
                        {row.cut_in.ready_to_close && (
                          <span className="badge b-green" style={{ marginTop: 3 }}>Ready</span>
                        )}
                      </td>
                      <td style={{ maxWidth: 300 }}>
                        {latest ? (
                          <div>
                            <div className="muted" style={{ fontSize: 11 }}>
                              {latest.d} {latest.u ? `· ${latest.u}` : ''}
                            </div>
                            <div style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontSize: 12 }}>
                              {latest.t.length > 140 ? latest.t.slice(0, 140) + '…' : latest.t}
                            </div>
                          </div>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                    </tr>
                    {isOpen && (
                      <tr style={{ background: '#f8fafc' }}>
                        <td />
                        <td colSpan={9} style={{ padding: 12 }}>
                          <div className="grid-2">
                            <div>
                              <div style={{ fontWeight: 600, marginBottom: 6 }}>
                                Impacted 12NC Parts ({row.parts.length})
                              </div>
                              <table className="data-table">
                                <thead>
                                  <tr>
                                    <th>SICR</th>
                                    <th>Tier</th>
                                    <th>12NC</th>
                                    <th>Description</th>
                                    <th>Product</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {row.parts.map((p, i) => (
                                    <tr key={`${p.sicr_id}-${p.nc}-${i}`}>
                                      <td>
                                        <button className="link-btn mono" onClick={() => onOpenSicr(p.sicr_id)}>
                                          {p.sicr_id}
                                        </button>
                                      </td>
                                      <td>
                                        <span className={`badge ${p.tier === 'T2' ? 'b-purple' : 'b-blue'}`}>{p.tier}</span>
                                      </td>
                                      <td className="mono">{p.nc}</td>
                                      <td>{p.name || '—'}</td>
                                      <td>{p.product || '—'}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                            <div>
                              <div style={{ fontWeight: 600, marginBottom: 6 }}>
                                Remarks Timeline ({row.remark_count})
                              </div>
                              {row.remarks.length === 0 ? (
                                <div className="muted">No remarks recorded.</div>
                              ) : (
                                <div style={{ maxHeight: 220, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 6 }}>
                                  {row.remarks.map((r, i) => (
                                    <div
                                      key={i}
                                      style={{
                                        background: '#fff',
                                        border: '1px solid var(--border)',
                                        borderRadius: 6,
                                        padding: '6px 9px',
                                        fontSize: 12,
                                      }}
                                    >
                                      <div className="muted" style={{ fontSize: 11 }}>
                                        {r.d} · {r.u || 'Tracker'} ({r.src})
                                      </div>
                                      <div style={{ whiteSpace: 'pre-wrap' }}>{r.t}</div>
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
