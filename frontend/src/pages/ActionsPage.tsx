import React, { useEffect, useState } from 'react'
import { apiGet, apiUrl } from '../api'
import { PriorityBadge } from '../components/Badges'
import type { MeUser } from '../types'

interface ActionRow {
  sicr_id: string
  supplier: string
  priority: string
  func: string
  func_label: string
  owner: string
  what: string
  count: number
  overdue: boolean
}

interface ActionsResp {
  counts_by_func: Record<string, number>
  total: number
  rows: ActionRow[]
}

interface Props {
  me: MeUser
  onOpenSicr: (id: string) => void
  notify: (msg: string, isErr?: boolean) => void
}

export function ActionsPage({ me, onOpenSicr, notify }: Props) {
  const [onlyMine, setOnlyMine] = useState(!me.is_admin && !me.is_viewer_only)
  const [funcFilter, setFuncFilter] = useState('')
  const [data, setData] = useState<ActionsResp | null>(null)
  const [loading, setLoading] = useState(true)

  async function load() {
    setLoading(true)
    try {
      const p = new URLSearchParams()
      p.set('only_mine', String(onlyMine))
      if (funcFilter) p.set('func', funcFilter)
      setData(await apiGet<ActionsResp>(`/actions?${p.toString()}`))
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [onlyMine, funcFilter])

  const exportUrl = apiUrl(`/actions/export?only_mine=${onlyMine}${funcFilter ? '&func=' + funcFilter : ''}`)

  return (
    <div>
      <div className="toolbar">
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
          <input type="checkbox" checked={onlyMine} onChange={(e) => setOnlyMine(e.target.checked)} />
          My Actions Only
        </label>
        <div style={{ flex: 1 }} />
        <span className="muted" style={{ fontSize: 12 }}>Total: <strong>{data?.total ?? 0}</strong> item(s)</span>
        <a className="btn btn-sm" style={{ textDecoration: 'none' }} href={exportUrl}>Export CSV</a>
      </div>

      <div className="pill-bar">
        <button className={`pill-btn ${!funcFilter ? 'active' : ''}`} onClick={() => setFuncFilter('')}>
          All Functions ({Object.values(data?.counts_by_func || {}).reduce((a, b) => a + b, 0)})
        </button>
        {me.functions.map((f) => {
          const cnt = data?.counts_by_func?.[f.key] || 0
          return (
            <button
              key={f.key}
              className={`pill-btn ${funcFilter === f.key ? 'active' : ''}`}
              onClick={() => setFuncFilter(funcFilter === f.key ? '' : f.key)}
            >
              {f.short} ({cnt})
            </button>
          )
        })}
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Priority</th>
              <th>SICR</th>
              <th>Supplier</th>
              <th>Function</th>
              <th>Owner</th>
              <th>Action Needed</th>
              <th className="num">Items</th>
            </tr>
          </thead>
          <tbody>
            {loading && !data ? (
              <tr><td colSpan={7} className="empty-state">Loading actions...</td></tr>
            ) : !data?.rows.length ? (
              <tr><td colSpan={7} className="empty-state">No pending actions found.</td></tr>
            ) : (
              data.rows.map((r, idx) => (
                <tr key={`${r.sicr_id}-${r.func}-${idx}`} className={r.overdue ? 'row-danger' : ''}>
                  <td>
                    <PriorityBadge value={r.priority} />
                    {r.overdue && <span className="badge b-red" style={{ marginLeft: 4 }}>OVERDUE</span>}
                  </td>
                  <td>
                    <button className="link-btn mono" onClick={() => onOpenSicr(r.sicr_id)}>
                      {r.sicr_id}
                    </button>
                  </td>
                  <td>{r.supplier || '—'}</td>
                  <td><span className="badge b-blue">{r.func_label}</span></td>
                  <td>{r.owner || <span className="muted">Unassigned</span>}</td>
                  <td>{r.what}</td>
                  <td className="num">{r.count}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
