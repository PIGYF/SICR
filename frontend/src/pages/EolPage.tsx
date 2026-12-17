import React, { useEffect, useState } from 'react'
import { apiDelete, apiGet, apiPost, apiPut } from '../api'
import { fmtMoney, fmtNum } from '../components/Badges'

interface EolComponent {
  key: string
  mpn: string
  desc: string
  sicrs: string[]
  no_ltb: { ld: string | null; now: number | null; sq: number | null; cons: number | null; rep_date: string | null }
  with_ltb: { ld: string | null; ltb_qty: number }
  bps: {
    bp: string
    bp_desc: string
    usage: number
    sap_stock: number
    no_ltb: { ld: string | null; skip?: boolean }
    with_ltb: { ld: string | null; skip?: boolean }
  }[]
}

interface EolMappingRow {
  id: number
  comp: string
  mpn: string
  comp_desc: string
  bp: string
  bp_desc: string
  usage: number
  sicr: string
  source: string
}

interface EolResp {
  kpis: { component_count: number; ld_within_3m: number; ltb_rest_opo: number; ltb_vendor_liab: number }
  permissions: { view_stock: boolean; edit_stock: boolean; edit_mapping: boolean; apply_linedown: boolean }
  components: EolComponent[]
  mappings: EolMappingRow[]
}

interface Props {
  notify: (msg: string, isErr?: boolean) => void
}

export function EolPage({ notify }: Props) {
  const [data, setData] = useState<EolResp | null>(null)
  const [tab, setTab] = useState<'coverage' | 'mappings'>('coverage')
  const [stockDraft, setStockDraft] = useState<Record<string, { qty: string; date: string }>>({})
  const [newMap, setNewMap] = useState({ comp: '', mpn: '', bp: '', usage: '1', sicr: '' })
  const [saving, setSaving] = useState(false)

  async function load() {
    try {
      const res = await apiGet<EolResp>('/eol')
      setData(res)
      const sd: Record<string, { qty: string; date: string }> = {}
      for (const c of res.components) {
        sd[c.key] = {
          qty: c.no_ltb.sq !== null && c.no_ltb.sq !== undefined ? String(c.no_ltb.sq) : '',
          date: c.no_ltb.rep_date || new Date().toISOString().slice(0, 10),
        }
      }
      setStockDraft(sd)
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function saveStock(key: string) {
    const d = stockDraft[key]
    if (!d || d.qty === '') return
    setSaving(true)
    try {
      await apiPut('/eol/supplier-stock', { comp_key: key, qty: Number(d.qty), report_date: d.date })
      notify(`Updated supplier stock for ${key}`)
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function applyLinedown() {
    setSaving(true)
    try {
      const res = await apiPost<{ filled: number }>('/eol/apply-linedown', {})
      notify(`Applied SZ line-down date to ${res.filled} empty 12NC(s)`)
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function addMapping() {
    setSaving(true)
    try {
      await apiPost('/eol/mappings', { ...newMap, usage: Number(newMap.usage) })
      setNewMap({ comp: '', mpn: '', bp: '', usage: '1', sicr: '' })
      notify('Added EOL mapping')
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function deleteMapping(id: number) {
    setSaving(true)
    try {
      await apiDelete(`/eol/mappings/${id}`)
      notify('Deleted EOL mapping')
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
        <div className="kpi-card">
          <div className="kpi-label">EOL Components</div>
          <div className="kpi-value">{k?.component_count ?? '—'}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Line-down &le; 3M (No LTB)</div>
          <div className="kpi-value" style={{ color: 'var(--danger)' }}>{k?.ld_within_3m ?? '—'}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">LTB Rest OPO (SZ)</div>
          <div className="kpi-value">{fmtMoney(k?.ltb_rest_opo)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">LTB Vendor Liability</div>
          <div className="kpi-value">{fmtMoney(k?.ltb_vendor_liab)}</div>
        </div>
      </div>

      <div className="toolbar">
        <button className={`btn btn-sm ${tab === 'coverage' ? 'btn-primary' : ''}`} onClick={() => setTab('coverage')}>
          Component Coverage ({data?.components.length ?? 0})
        </button>
        <button className={`btn btn-sm ${tab === 'mappings' ? 'btn-primary' : ''}`} onClick={() => setTab('mappings')}>
          EOL Mappings ({data?.mappings.length ?? 0})
        </button>
        <div style={{ flex: 1 }} />
        {data?.permissions.apply_linedown && (
          <button className="btn btn-sm btn-primary" disabled={saving} onClick={applyLinedown}>
            Apply Calculated SZ Line-down to Empty 12NCs
          </button>
        )}
      </div>

      {tab === 'coverage' ? (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>EOL Component / MPN</th>
                <th>Linked SICRs</th>
                <th>Buy Parts (Usage / SAP Stock)</th>
                {data?.permissions.view_stock && <th>Supplier Stock (Edit)</th>}
                {data?.permissions.view_stock && <th className="num">Net Remaining</th>}
                <th>Line-down (No LTB)</th>
                <th>Line-down (With LTB)</th>
              </tr>
            </thead>
            <tbody>
              {!data?.components.length ? (
                <tr><td colSpan={7} className="empty-state">No EOL mappings loaded. Import SICR.xlsx (05_EOL Inventory Tracking) or add manually.</td></tr>
              ) : (
                data.components.map((c) => (
                  <tr key={c.key}>
                    <td>
                      <div className="mono" style={{ fontWeight: 700 }}>{c.key}</div>
                      {c.mpn && <div className="muted" style={{ fontSize: 11 }}>MPN: {c.mpn}</div>}
                      {c.desc && <div className="muted" style={{ fontSize: 11 }}>{c.desc}</div>}
                    </td>
                    <td className="mono" style={{ fontSize: 11 }}>{c.sicrs.join(', ') || '—'}</td>
                    <td>
                      {c.bps.map((bp) => (
                        <div key={bp.bp} className="mono" style={{ fontSize: 11.5 }}>
                          {bp.bp} <span className="muted">×{bp.usage} · SAP:{fmtNum(bp.sap_stock)}</span>
                          {bp.no_ltb.ld && <span className="badge b-amber" style={{ marginLeft: 5 }}>{bp.no_ltb.ld}</span>}
                        </div>
                      ))}
                    </td>
                    {data.permissions.view_stock && (
                      <td>
                        <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                          <input
                            type="number"
                            min={0}
                            style={{ width: 80 }}
                            disabled={!data.permissions.edit_stock}
                            value={stockDraft[c.key]?.qty ?? ''}
                            onChange={(e) => setStockDraft({ ...stockDraft, [c.key]: { ...stockDraft[c.key], qty: e.target.value } })}
                          />
                          <input
                            type="date"
                            style={{ width: 125 }}
                            disabled={!data.permissions.edit_stock}
                            value={stockDraft[c.key]?.date ?? ''}
                            onChange={(e) => setStockDraft({ ...stockDraft, [c.key]: { ...stockDraft[c.key], date: e.target.value } })}
                          />
                          {data.permissions.edit_stock && (
                            <button className="btn btn-sm" disabled={saving} onClick={() => saveStock(c.key)}>Save</button>
                          )}
                        </div>
                      </td>
                    )}
                    {data.permissions.view_stock && (
                      <td className="num mono">
                        {fmtNum(c.no_ltb.now)}
                        {c.no_ltb.cons ? <div className="muted" style={{ fontSize: 10.5 }}>(-{fmtNum(c.no_ltb.cons)} MB51)</div> : null}
                      </td>
                    )}
                    <td className="mono" style={{ fontWeight: 600 }}>{c.no_ltb.ld || 'Covered'}</td>
                    <td className="mono">
                      {c.with_ltb.ld || 'Covered'}
                      {c.with_ltb.ltb_qty > 0 && <div className="muted" style={{ fontSize: 10.5 }}>+{fmtNum(c.with_ltb.ltb_qty)} LTB</div>}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <div>
          {data?.permissions.edit_mapping && (
            <div className="card" style={{ marginBottom: 12 }}>
              <div className="card-body">
                <div className="toolbar" style={{ marginBottom: 0 }}>
                  <input type="text" placeholder="EOL Component" value={newMap.comp} onChange={(e) => setNewMap({ ...newMap, comp: e.target.value })} />
                  <input type="text" placeholder="MPN" value={newMap.mpn} onChange={(e) => setNewMap({ ...newMap, mpn: e.target.value })} />
                  <input type="text" className="mono" placeholder="Buy Part 12NC" value={newMap.bp} onChange={(e) => setNewMap({ ...newMap, bp: e.target.value })} />
                  <input type="number" min={0.01} step="any" style={{ width: 80 }} placeholder="Usage" value={newMap.usage} onChange={(e) => setNewMap({ ...newMap, usage: e.target.value })} />
                  <input type="text" className="mono" placeholder="Parent SICR" value={newMap.sicr} onChange={(e) => setNewMap({ ...newMap, sicr: e.target.value })} />
                  <button className="btn btn-primary btn-sm" disabled={saving} onClick={addMapping}>+ Add Mapping</button>
                </div>
              </div>
            </div>
          )}
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr><th>Component</th><th>MPN</th><th>Buy Part</th><th className="num">Usage</th><th>SICR</th><th>Source</th>{data?.permissions.edit_mapping && <th />}</tr>
              </thead>
              <tbody>
                {(data?.mappings || []).map((m) => (
                  <tr key={m.id}>
                    <td className="mono">{m.comp}</td>
                    <td className="mono">{m.mpn}</td>
                    <td className="mono">{m.bp}</td>
                    <td className="num">{m.usage}</td>
                    <td className="mono">{m.sicr}</td>
                    <td>{m.source}</td>
                    {data?.permissions.edit_mapping && (
                      <td>
                        <button className="btn btn-sm" disabled={saving} onClick={() => deleteMapping(m.id)}>Delete</button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
