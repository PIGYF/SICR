import React, { useEffect, useState } from 'react'
import { apiGet, apiPut, apiUrl } from '../api'
import { fmtMoney, fmtNum } from '../components/Badges'

interface LtbMonth {
  month: string
  consumed: number
  remaining: number | null
}

interface LtbBaselineHist {
  id: number
  baseline_qty: number | null
  baseline_date: string | null
  note: string
  updated_by: string
  updated_at: string
}

interface LtbRow {
  id: number
  sicr: string
  supplier: string
  item_nc: string
  description: string
  item_type: string
  po: string
  qty: number | null
  cost: number | null
  rest_opo: number | null
  vendor_liab: number | null
  excess: number | null
  updated_date: string | null
  baseline_qty: number | null
  baseline_date: string | null
  baseline_is_manual: boolean
  baseline_history?: LtbBaselineHist[]
  reported_qty?: number | null
  reported_vs_calc_diff?: number | null
  consumed: number
  remaining: number | null
  avg_3m: number
  run_out: string | null
  line_down: string | null
  cut_in: string | null
  short: boolean
  stale: boolean
  months: LtbMonth[]
}

interface LtbResp {
  kpis: {
    line_count: number
    rest_opo: number
    vendor_liab: number
    excess: number
    runout_before_cutin: number
    stale_90d: number
  }
  can_edit: boolean
  mb51_import_log: string | null
  rows: LtbRow[]
}

interface Props {
  notify: (msg: string, isErr?: boolean) => void
}

function TrendChart({ months }: { months: LtbMonth[] }) {
  const maxCons = Math.max(1, ...months.map((m) => m.consumed))
  const maxRem = Math.max(1, ...months.map((m) => m.remaining ?? 0))
  const w = 640
  const h = 150
  const padL = 36
  const padB = 26
  const padT = 14
  const plotW = w - padL - 16
  const plotH = h - padB - padT
  const step = plotW / Math.max(1, months.length)

  const linePts = months
    .map((m, i) => {
      if (m.remaining === null) return null
      const x = padL + i * step + step / 2
      const y = padT + plotH - (m.remaining / maxRem) * plotH
      return `${x},${y}`
    })
    .filter(Boolean)
    .join(' ')

  return (
    <svg width="100%" viewBox={`0 0 ${w} ${h}`} style={{ maxWidth: 680, background: '#fff', border: '1px solid var(--border)', borderRadius: 6 }}>
      {months.map((m, i) => {
        const bh = (m.consumed / maxCons) * plotH
        const x = padL + i * step + 6
        const bw = Math.max(8, step - 12)
        const y = padT + plotH - bh
        return (
          <g key={m.month}>
            <rect x={x} y={y} width={bw} height={bh} fill="#93c5fd" rx={2} />
            <text x={x + bw / 2} y={h - 8} textAnchor="middle" fontSize="9" fill="#667085">
              {m.month.slice(2)}
            </text>
            {m.consumed > 0 && (
              <text x={x + bw / 2} y={y - 3} textAnchor="middle" fontSize="9" fill="#1d4ed8">
                {Math.round(m.consumed)}
              </text>
            )}
          </g>
        )
      })}
      {linePts && <polyline fill="none" stroke="#0b5ed7" strokeWidth="2" points={linePts} />}
      <text x={6} y={12} fontSize="9" fill="#667085">12M Consumed (bars) &amp; Remaining (line)</text>
    </svg>
  )
}

export function LtbPage({ notify }: Props) {
  const [data, setData] = useState<LtbResp | null>(null)
  const [q, setQ] = useState('')
  const [expanded, setExpanded] = useState<Record<number, boolean>>({})
  const [drafts, setDrafts] = useState<Record<number, { qty: string; date: string; note: string }>>({})
  const [saving, setSaving] = useState(false)

  async function load() {
    try {
      const qs = q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''
      const res = await apiGet<LtbResp>(`/ltb${qs}`)
      setData(res)
      const d: Record<number, { qty: string; date: string; note: string }> = {}
      for (const r of res.rows) {
        d[r.id] = {
          qty: r.baseline_qty !== null && r.baseline_qty !== undefined ? String(r.baseline_qty) : '',
          date: r.baseline_date || '',
          note: '',
        }
      }
      setDrafts(d)
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  useEffect(() => {
    const t = setTimeout(() => void load(), 150)
    return () => clearTimeout(t)
  }, [q])

  async function saveBaseline(id: number) {
    const d = drafts[id]
    if (!d) return
    setSaving(true)
    try {
      await apiPut(`/ltb/${id}/baseline`, {
        baseline_qty: d.qty === '' ? null : Number(d.qty),
        baseline_date: d.date || null,
        note: d.note || '',
      })
      notify('Saved LTB baseline (history recorded & preserved across Excel re-uploads)')
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  const k = data?.kpis

  return (
    <div>
      <div className="kpi-grid">
        <div className="kpi-card"><div className="kpi-label">SZ LTB Lines</div><div className="kpi-value">{k?.line_count ?? '—'}</div></div>
        <div className="kpi-card"><div className="kpi-label">Rest OPO</div><div className="kpi-value">{fmtMoney(k?.rest_opo)}</div></div>
        <div className="kpi-card"><div className="kpi-label">Vendor Liability</div><div className="kpi-value">{fmtMoney(k?.vendor_liab)}</div></div>
        <div className="kpi-card"><div className="kpi-label">Run-out &lt; Cut-in</div><div className="kpi-value" style={{ color: 'var(--danger)' }}>{k?.runout_before_cutin ?? '—'}</div></div>
        <div className="kpi-card"><div className="kpi-label">Stale &gt; 90 Days</div><div className="kpi-value" style={{ color: 'var(--warn)' }}>{k?.stale_90d ?? '—'}</div></div>
      </div>

      <div className="toolbar">
        <input
          type="text"
          style={{ width: 280 }}
          placeholder="Search SICR, supplier, 12NC, PO..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <div style={{ flex: 1 }} />
        {data?.mb51_import_log && <span className="muted" style={{ fontSize: 12 }}>MB51: {data.mb51_import_log}</span>}
        <a className="btn btn-sm" style={{ textDecoration: 'none' }} href={apiUrl(`/ltb/export${q ? '?q=' + encodeURIComponent(q) : ''}`)}>
          Export CSV
        </a>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th style={{ width: 28 }} />
              <th>SICR / Supplier</th>
              <th>Item / PO</th>
              <th className="num">LTB Qty / Cost</th>
              <th className="num">Rest OPO</th>
              <th>Baseline (Editable)</th>
              <th className="num">Consumed / Rem</th>
              <th className="num">3M Avg</th>
              <th>Run-out vs Cut-in</th>
              <th>Updated</th>
            </tr>
          </thead>
          <tbody>
            {!data?.rows.length ? (
              <tr><td colSpan={10} className="empty-state">No SZ LTB items found. Import SICR.xlsx (06_LTB_Tracking).</td></tr>
            ) : (
              data.rows.map((r) => {
                const isOpen = !!expanded[r.id]
                return (
                  <React.Fragment key={r.id}>
                    <tr className={r.short ? 'row-danger' : r.stale ? 'row-warn' : ''}>
                      <td>
                        <button
                          className="btn btn-sm"
                          style={{ padding: '1px 5px', fontSize: 11 }}
                          onClick={() => setExpanded({ ...expanded, [r.id]: !isOpen })}
                          title="Show 12M trend"
                        >
                          {isOpen ? '−' : '+'}
                        </button>
                      </td>
                      <td>
                        <div className="mono" style={{ fontWeight: 600 }}>{r.sicr}</div>
                        <div className="muted" style={{ fontSize: 11.5 }}>{r.supplier}</div>
                      </td>
                      <td>
                        <div className="mono">{r.item_nc}</div>
                        <div className="muted" style={{ fontSize: 11 }}>{r.description}</div>
                        {r.po && <div className="mono muted" style={{ fontSize: 11 }}>PO: {r.po}</div>}
                      </td>
                      <td className="num mono">
                        <div>{fmtNum(r.qty)}</div>
                        <div className="muted" style={{ fontSize: 11 }}>{fmtMoney(r.cost)}</div>
                      </td>
                      <td className="num mono">{fmtMoney(r.rest_opo)}</td>
                      <td>
                        <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                          <input
                            type="number"
                            min={0}
                            style={{ width: 72 }}
                            disabled={!data.can_edit}
                            value={drafts[r.id]?.qty ?? ''}
                            onChange={(e) => setDrafts({ ...drafts, [r.id]: { ...drafts[r.id], qty: e.target.value } })}
                          />
                          <input
                            type="date"
                            style={{ width: 122 }}
                            disabled={!data.can_edit}
                            value={drafts[r.id]?.date ?? ''}
                            onChange={(e) => setDrafts({ ...drafts, [r.id]: { ...drafts[r.id], date: e.target.value } })}
                          />
                          {data.can_edit && (
                            <button className="btn btn-sm" disabled={saving} onClick={() => saveBaseline(r.id)}>Save</button>
                          )}
                        </div>
                        {r.baseline_is_manual && <span className="badge b-blue" style={{ marginTop: 3 }}>Manual baseline</span>}
                      </td>
                      <td className="num mono">
                        <div>-{fmtNum(r.consumed)}</div>
                        <div><strong>{fmtNum(r.remaining)}</strong></div>
                        {r.reported_vs_calc_diff !== null && r.reported_vs_calc_diff !== undefined && r.reported_vs_calc_diff !== 0 && (
                          <div className="muted" style={{ fontSize: 10.5 }} title="Supplier reported baseline vs calculated remaining">
                            Δ {fmtNum(r.reported_vs_calc_diff)}
                          </div>
                        )}
                      </td>
                      <td className="num mono">{fmtNum(r.avg_3m, 1)}/m</td>
                      <td className="mono">
                        <div>RO: {r.run_out || '—'}</div>
                        <div className="muted" style={{ fontSize: 11 }}>CI: {r.cut_in || '—'}</div>
                        {r.short && <span className="badge b-red">RUN-OUT &lt; CUT-IN</span>}
                      </td>
                      <td className="mono" style={{ fontSize: 11.5 }}>
                        {r.updated_date || '—'}
                        {r.stale && <div><span className="badge b-amber">&gt;90d stale</span></div>}
                      </td>
                    </tr>
                    {isOpen && (
                      <tr style={{ background: '#f8fafc' }}>
                        <td />
                        <td colSpan={9} style={{ padding: 12 }}>
                          <div className="grid-2" style={{ alignItems: 'start' }}>
                            <div>
                              <TrendChart months={r.months} />
                              <div className="muted" style={{ fontSize: 11.5, marginTop: 6 }}>
                                Supplier Reported Baseline: <strong>{fmtNum(r.reported_qty)}</strong> · Calculated Remaining: <strong>{fmtNum(r.remaining)}</strong> · Deviation: <strong>{fmtNum(r.reported_vs_calc_diff)}</strong>
                              </div>
                            </div>
                            <div>
                              <div style={{ fontWeight: 600, fontSize: 12, marginBottom: 6 }}>
                                Baseline Update History ({r.baseline_history?.length ?? 0})
                              </div>
                              {data.can_edit && (
                                <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
                                  <input
                                    type="text"
                                    style={{ flex: 1 }}
                                    placeholder="Optional note for next baseline save..."
                                    value={drafts[r.id]?.note ?? ''}
                                    onChange={(e) => setDrafts({ ...drafts, [r.id]: { ...drafts[r.id], note: e.target.value } })}
                                  />
                                </div>
                              )}
                              <table className="data-table">
                                <thead>
                                  <tr><th>Date</th><th className="num">Qty</th><th>By / When</th><th>Note</th></tr>
                                </thead>
                                <tbody>
                                  {!r.baseline_history?.length ? (
                                    <tr><td colSpan={4} className="empty-state">No manual baseline updates recorded yet.</td></tr>
                                  ) : (
                                    r.baseline_history.map((h) => (
                                      <tr key={h.id}>
                                        <td className="mono">{h.baseline_date || '—'}</td>
                                        <td className="num mono">{fmtNum(h.baseline_qty)}</td>
                                        <td style={{ fontSize: 11 }}>{h.updated_by} · {h.updated_at}</td>
                                        <td style={{ fontSize: 11 }}>{h.note || '—'}</td>
                                      </tr>
                                    ))
                                  )}
                                </tbody>
                              </table>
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
