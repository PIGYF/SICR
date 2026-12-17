import React, { useEffect, useState } from 'react'
import { apiGet, apiUrl } from '../api'

interface PerfRow {
  supplier: string
  sicr_count: number
  part_count: number
  eol_count: number
  eol_pct: number
  avg_notice_days: number | null
  lt_90d: number
  lt_180d: number
  ltb_count: number
  ltb_pct: number
  redesign_count: number
  redesign_pct: number
  apqp_done: number
  apqp_on_time: number
  critical_count: number
  gap_count: number
}

interface Props {
  notify: (msg: string, isErr?: boolean) => void
}

export function SupplierPerfPage({ notify }: Props) {
  const [rows, setRows] = useState<PerfRow[]>([])
  const [q, setQ] = useState('')

  useEffect(() => {
    apiGet<{ rows: PerfRow[] }>('/supplier-performance')
      .then((res) => setRows(res.rows))
      .catch((err) => notify((err as Error).message, true))
  }, [])

  const filtered = rows.filter((r) => !q.trim() || r.supplier.toLowerCase().includes(q.trim().toLowerCase()))

  return (
    <div>
      <div className="toolbar">
        <input
          type="text"
          style={{ width: 280 }}
          placeholder="Filter supplier..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <div style={{ flex: 1 }} />
        <span className="muted" style={{ fontSize: 12 }}>{filtered.length} supplier(s)</span>
        <a className="btn btn-sm" style={{ textDecoration: 'none' }} href={apiUrl('/supplier-performance/export')}>
          Export CSV
        </a>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Supplier</th>
              <th className="num">SICRs</th>
              <th className="num">12NCs</th>
              <th className="num">EOL (%)</th>
              <th className="num">Avg Notice (d)</th>
              <th className="num">&lt;90d</th>
              <th className="num">&lt;180d</th>
              <th className="num">LTB (%)</th>
              <th className="num">Redesign (%)</th>
              <th className="num">APQP On-time</th>
              <th className="num">Critical</th>
              <th className="num">Gap</th>
            </tr>
          </thead>
          <tbody>
            {!filtered.length ? (
              <tr><td colSpan={12} className="empty-state">No supplier data available.</td></tr>
            ) : (
              filtered.map((r) => (
                <tr key={r.supplier}>
                  <td style={{ fontWeight: 600 }}>{r.supplier}</td>
                  <td className="num">{r.sicr_count}</td>
                  <td className="num">{r.part_count}</td>
                  <td className="num">{r.eol_count} ({r.eol_pct}%)</td>
                  <td className="num mono">{r.avg_notice_days ?? '—'}</td>
                  <td className="num">{r.lt_90d > 0 ? <span className="badge b-red">{r.lt_90d}</span> : 0}</td>
                  <td className="num">{r.lt_180d > 0 ? <span className="badge b-amber">{r.lt_180d}</span> : 0}</td>
                  <td className="num">{r.ltb_count} ({r.ltb_pct}%)</td>
                  <td className="num">{r.redesign_count} ({r.redesign_pct}%)</td>
                  <td className="num">{r.apqp_on_time}/{r.apqp_done}</td>
                  <td className="num">{r.critical_count > 0 ? <span className="badge b-red">{r.critical_count}</span> : 0}</td>
                  <td className="num">{r.gap_count > 0 ? <span className="badge b-red">{r.gap_count}</span> : 0}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
