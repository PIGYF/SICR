import React, { useEffect, useState } from 'react'
import { apiGet, apiPut } from '../api'

interface ApqpGroupRow {
  ref: string
  ref_type: string
  ncs: string[]
  sicrs: string[]
  cross_sicr: boolean
  crs: string[]
  sqes: string[]
  effective_plan: string | null
  effective_done: string | null
  override_plan: string | null
  override_done: string | null
  status: string
}

interface ApqpResp {
  can_edit: boolean
  groups: ApqpGroupRow[]
  unassigned: { sicr_id: string; nc: string; name: string; new_nc: string; cr: string; plan: string }[]
}

interface Props {
  onOpenSicr: (id: string) => void
  notify: (msg: string, isErr?: boolean) => void
}

export function ApqpPage({ onOpenSicr, notify }: Props) {
  const [data, setData] = useState<ApqpResp | null>(null)
  const [drafts, setDrafts] = useState<Record<string, { plan: string; done: string }>>({})
  const [saving, setSaving] = useState(false)

  async function load() {
    try {
      const res = await apiGet<ApqpResp>('/apqp')
      setData(res)
      const d: Record<string, { plan: string; done: string }> = {}
      for (const g of res.groups) {
        d[g.ref] = { plan: g.override_plan || g.effective_plan || '', done: g.override_done || g.effective_done || '' }
      }
      setDrafts(d)
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function saveGroup(ref: string) {
    setSaving(true)
    try {
      await apiPut(`/apqp/${encodeURIComponent(ref)}`, {
        plan_date: drafts[ref]?.plan || null,
        done_date: drafts[ref]?.done || null,
      })
      notify(`Updated APQP group ${ref}`)
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div>
      <div className="card" style={{ marginBottom: 14 }}>
        <div className="card-header">
          <h3 className="card-title">Cross-SICR APQP Groups ({data?.groups.length ?? 0})</h3>
          <span className="muted" style={{ fontSize: 12 }}>Grouped by exact APQP Ref (New 12NC or APQP PO)</span>
        </div>
        <div className="card-body" style={{ padding: 0 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>APQP Ref</th>
                <th>Type</th>
                <th>SICRs</th>
                <th>12NCs</th>
                <th>SQE</th>
                <th>Plan Date</th>
                <th>Done Date</th>
                <th>Status</th>
                {data?.can_edit && <th>Save</th>}
              </tr>
            </thead>
            <tbody>
              {!data?.groups.length ? (
                <tr><td colSpan={9} className="empty-state">No APQP groups assigned yet. Assign APQP Ref in SICR Detail.</td></tr>
              ) : (
                data.groups.map((g) => (
                  <tr key={g.ref} className={g.status === 'Overdue' ? 'row-danger' : ''}>
                    <td className="mono" style={{ fontWeight: 700 }}>
                      {g.ref} {g.cross_sicr && <span className="badge b-purple">Cross-SICR</span>}
                    </td>
                    <td>{g.ref_type}</td>
                    <td>
                      {g.sicrs.map((s) => (
                        <button key={s} className="link-btn mono" style={{ marginRight: 6, fontSize: 11.5 }} onClick={() => onOpenSicr(s)}>
                          {s}
                        </button>
                      ))}
                    </td>
                    <td className="mono" style={{ fontSize: 11.5 }}>{g.ncs.join(', ')}</td>
                    <td>{g.sqes.join(', ') || '—'}</td>
                    <td>
                      <input
                        type="date"
                        disabled={!data.can_edit}
                        value={drafts[g.ref]?.plan || ''}
                        onChange={(e) => setDrafts({ ...drafts, [g.ref]: { ...drafts[g.ref], plan: e.target.value } })}
                      />
                    </td>
                    <td>
                      <input
                        type="date"
                        disabled={!data.can_edit}
                        value={drafts[g.ref]?.done || ''}
                        onChange={(e) => setDrafts({ ...drafts, [g.ref]: { ...drafts[g.ref], done: e.target.value } })}
                      />
                    </td>
                    <td>
                      <span className={`badge ${g.status === 'done' ? 'b-green' : g.status === 'Overdue' ? 'b-red' : 'b-blue'}`}>
                        {g.status}
                      </span>
                    </td>
                    {data.can_edit && (
                      <td>
                        <button className="btn btn-sm btn-primary" disabled={saving} onClick={() => saveGroup(g.ref)}>Save</button>
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Unassigned APQP=Y Tier-1 Parts ({data?.unassigned.length ?? 0})</h3>
        </div>
        <div className="card-body" style={{ padding: 0 }}>
          <table className="data-table">
            <thead>
              <tr><th>SICR</th><th>12NC</th><th>Description</th><th>New 12NC</th><th>CR</th><th>Plan</th></tr>
            </thead>
            <tbody>
              {!data?.unassigned.length ? (
                <tr><td colSpan={6} className="empty-state">All APQP=Y parts have an APQP Ref assigned or are complete.</td></tr>
              ) : (
                data.unassigned.map((u, i) => (
                  <tr key={`${u.sicr_id}-${u.nc}-${i}`}>
                    <td><button className="link-btn mono" onClick={() => onOpenSicr(u.sicr_id)}>{u.sicr_id}</button></td>
                    <td className="mono">{u.nc}</td>
                    <td>{u.name}</td>
                    <td className="mono">{u.new_nc || '—'}</td>
                    <td className="mono">{u.cr}</td>
                    <td className="mono">{u.plan || '—'}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
