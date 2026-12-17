import React, { useEffect, useState } from 'react'
import { apiGet, apiPost, apiPut, apiUpload, apiUrl } from '../api'

interface OwnerRow {
  id: string
  supplier: string
  products: string[]
  function: string
  mp_owner: string
  rd_owner: string
  eco_owner: string
  ppm_owner: string
  sqe2_owner: string
  suggestions: Record<string, string | null>
}

interface OwnersResp {
  kpis: { field: string; label: string; missing: number }[]
  permissions: { owners: Record<string, boolean>; upload_vendor: boolean }
  rows: OwnerRow[]
  vendors: { vendor: string; open_sicr: number; sqe_owner: string; buyer_owner: string }[]
}

interface Props {
  onOpenSicr: (id: string) => void
  notify: (msg: string, isErr?: boolean) => void
}

export function OwnersPage({ onOpenSicr, notify }: Props) {
  const [data, setData] = useState<OwnersResp | null>(null)
  const [q, setQ] = useState('')
  const [missingField, setMissingField] = useState('')
  const [tab, setTab] = useState<'sicr' | 'vendor'>('sicr')
  const [edits, setEdits] = useState<Record<string, Record<string, string>>>({})
  const [saving, setSaving] = useState(false)

  async function load() {
    try {
      const p = new URLSearchParams()
      if (q.trim()) p.set('q', q.trim())
      if (missingField) p.set('missing_field', missingField)
      const res = await apiGet<OwnersResp>(`/owners${p.toString() ? '?' + p.toString() : ''}`)
      setData(res)
      setEdits({})
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  useEffect(() => {
    const t = setTimeout(() => void load(), 150)
    return () => clearTimeout(t)
  }, [q, missingField])

  function setCell(sicrId: string, field: string, value: string) {
    setEdits((prev) => ({ ...prev, [sicrId]: { ...(prev[sicrId] || {}), [field]: value } }))
  }

  async function saveBulk() {
    setSaving(true)
    try {
      const res = await apiPut<{ saved: number }>('/owners/bulk', { updates: edits })
      notify(`Saved ${res.saved} owner update(s)`)
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function applySuggestions() {
    setSaving(true)
    try {
      const res = await apiPost<{ filled: number }>('/owners/apply-suggestions', {})
      notify(`Auto-filled ${res.filled} empty owner field(s) from 10_Function_Owner rules`)
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function uploadVendor(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    setSaving(true)
    try {
      await apiUpload('/imports/vendor-owner', file)
      notify('Vendor owner mapping uploaded')
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
      e.target.value = ''
    }
  }

  const editCount = Object.keys(edits).length

  return (
    <div>
      <div className="kpi-grid">
        {(data?.kpis || []).map((k) => (
          <button
            key={k.field}
            className={`kpi-card ${missingField === k.field ? 'active' : ''}`}
            onClick={() => setMissingField(missingField === k.field ? '' : k.field)}
          >
            <div className="kpi-label">Missing {k.label}</div>
            <div className="kpi-value" style={{ color: k.missing > 0 ? 'var(--warn)' : 'var(--ok)' }}>
              {k.missing}
            </div>
            <div className="kpi-sub">Click to filter</div>
          </button>
        ))}
      </div>

      <div className="toolbar">
        <button className={`btn btn-sm ${tab === 'sicr' ? 'btn-primary' : ''}`} onClick={() => setTab('sicr')}>
          SICR Owners ({data?.rows.length ?? 0})
        </button>
        <button className={`btn btn-sm ${tab === 'vendor' ? 'btn-primary' : ''}`} onClick={() => setTab('vendor')}>
          Vendor → SQE &amp; Buyer ({data?.vendors.length ?? 0})
        </button>
        {tab === 'sicr' && (
          <>
            <input type="text" style={{ width: 240 }} placeholder="Search SICR, supplier, owner..." value={q} onChange={(e) => setQ(e.target.value)} />
            <div style={{ flex: 1 }} />
            <button className="btn btn-sm" disabled={saving} onClick={applySuggestions}>
              Apply Rule Suggestions
            </button>
            <button className="btn btn-sm btn-primary" disabled={saving || editCount === 0} onClick={saveBulk}>
              Save Changes ({editCount})
            </button>
          </>
        )}
        {tab === 'vendor' && (
          <>
            <div style={{ flex: 1 }} />
            <a className="btn btn-sm" style={{ textDecoration: 'none' }} href={apiUrl('/owners/vendor-template')}>
              Download CSV Template
            </a>
            {data?.permissions.upload_vendor && (
              <label className="btn btn-sm btn-primary" style={{ cursor: 'pointer' }}>
                Upload Vendor Owner (.xlsx/.csv)
                <input type="file" accept=".xlsx,.csv" style={{ display: 'none' }} onChange={uploadVendor} />
              </label>
            )}
          </>
        )}
      </div>

      {tab === 'sicr' ? (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>SICR</th>
                <th>Supplier / Function</th>
                <th>MP Owner</th>
                <th>R&amp;D Owner</th>
                <th>ECO Owner</th>
                <th>Procurement Owner</th>
                <th>SQE Tier-2</th>
              </tr>
            </thead>
            <tbody>
              {(data?.rows || []).map((r) => {
                const ed = edits[r.id] || {}
                const p = data?.permissions.owners || {}
                return (
                  <tr key={r.id}>
                    <td><button className="link-btn mono" onClick={() => onOpenSicr(r.id)}>{r.id}</button></td>
                    <td>
                      <div>{r.supplier}</div>
                      <div className="muted" style={{ fontSize: 11 }}>{r.function || r.products.join(', ') || '—'}</div>
                    </td>
                    {(['mp_owner', 'rd_owner', 'eco_owner', 'ppm_owner', 'sqe2_owner'] as const).map((field) => (
                      <td key={field}>
                        <input
                          type="text"
                          style={{ width: 135 }}
                          disabled={!p[field]}
                          value={ed[field] !== undefined ? ed[field] : (r[field] || '')}
                          placeholder={r.suggestions[field] ? `Suggest: ${r.suggestions[field]}` : ''}
                          onChange={(e) => setCell(r.id, field, e.target.value)}
                        />
                      </td>
                    ))}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr><th>Vendor</th><th className="num">Open SICRs</th><th>SQE Owner</th><th>Buyer Owner</th></tr>
            </thead>
            <tbody>
              {(data?.vendors || []).map((v) => (
                <tr key={v.vendor}>
                  <td style={{ fontWeight: 600 }}>{v.vendor}</td>
                  <td className="num">{v.open_sicr}</td>
                  <td>{v.sqe_owner || <span className="muted">—</span>}</td>
                  <td>{v.buyer_owner || <span className="muted">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
