import React, { useEffect, useState } from 'react'
import { apiDelete, apiGet, apiPost, apiPut } from '../api'

interface MaintOverview {
  init_mode: boolean
  cr_template_anchors: string[]
  ai_configured: boolean
  ai_model: string
  ai_base_url: string
  counts: Record<string, number>
  batches: {
    batch_id: string
    kind: string
    filename: string
    row_count: number
    imported_by: string
    imported_at: string
    deleted_at: string | null
  }[]
  snapshots: { name: string; size_bytes: number; created_at: string }[]
}

interface FilterCandidate {
  id: string
  parent_uid: string
  supplier: string
  category: string
  import_batch_id: string
  created_date: string
}

interface VendorAliasRow {
  id: number
  alias_raw: string
  alias_norm: string
  canonical_supplier: string
  confirmed_by: string
  confirmed_at: string
}

interface Props {
  isAdmin: boolean
  notify: (msg: string, isErr?: boolean) => void
}

const CATEGORIES = [
  { key: 'sicr', label: 'SICR (Children, 12NCs, Remarks)' },
  { key: 'ltb', label: 'LTB (+ Baseline History)' },
  { key: 'eol', label: 'EOL Mapping (+ Supplier Stock)' },
  { key: 'cr', label: 'CR (+ CR Word Docs & Checks)' },
  { key: 'apqp', label: 'APQP Groups' },
  { key: 'mb51', label: 'SAP MB51' },
  { key: 'stock', label: 'SAP Stock' },
  { key: 'md04', label: 'SAP MD04' },
]

export function DataMaintenancePanel({ isAdmin, notify }: Props) {
  const [ov, setOv] = useState<MaintOverview | null>(null)
  const [aliases, setAliases] = useState<VendorAliasRow[]>([])
  const [anchorsText, setAnchorsText] = useState('')
  const [newAliasRaw, setNewAliasRaw] = useState('')
  const [newAliasCanon, setNewAliasCanon] = useState('')

  // Delete builder state
  const [mode, setMode] = useState<'batch' | 'category' | 'filter' | 'clear_all'>('batch')
  const [selectedBatch, setSelectedBatch] = useState('')
  const [selectedCats, setSelectedCats] = useState<string[]>([])
  const [filterQ, setFilterQ] = useState({ sicr_q: '', supplier_q: '', date_from: '', date_to: '' })
  const [candidates, setCandidates] = useState<FilterCandidate[]>([])
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [preview, setPreview] = useState<{ counts: Record<string, number>; total: number } | null>(null)
  const [confirmText, setConfirmText] = useState('')
  const [busy, setBusy] = useState(false)

  async function loadAll() {
    if (!isAdmin) return
    try {
      const [o, a] = await Promise.all([
        apiGet<MaintOverview>('/admin/maintenance/overview'),
        apiGet<{ rows: VendorAliasRow[] }>('/owners/vendor-aliases'),
      ])
      setOv(o)
      setAnchorsText((o.cr_template_anchors || []).join('\n'))
      setAliases(a.rows)
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  useEffect(() => {
    void loadAll()
  }, [isAdmin])

  async function toggleInitMode() {
    if (!ov) return
    try {
      await apiPut('/admin/maintenance/settings', { init_mode: !ov.init_mode })
      notify(`Initialization mode ${!ov.init_mode ? 'ENABLED' : 'DISABLED'}`)
      await loadAll()
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  async function saveAnchors() {
    const arr = anchorsText.split('\n').map((s) => s.trim()).filter(Boolean)
    try {
      await apiPut('/admin/maintenance/settings', { cr_template_anchors: arr })
      notify('Saved CR Word template section anchors')
      await loadAll()
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  async function searchCandidates() {
    const p = new URLSearchParams()
    if (filterQ.sicr_q) p.set('sicr_q', filterQ.sicr_q)
    if (filterQ.supplier_q) p.set('supplier_q', filterQ.supplier_q)
    if (filterQ.date_from) p.set('date_from', filterQ.date_from)
    if (filterQ.date_to) p.set('date_to', filterQ.date_to)
    try {
      const res = await apiGet<{ rows: FilterCandidate[] }>(`/admin/maintenance/filter-candidates?${p.toString()}`)
      setCandidates(res.rows)
      setSelectedIds([])
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  async function runPreview() {
    setBusy(true)
    try {
      const res = await apiPost<{ counts: Record<string, number>; total: number }>('/admin/maintenance/preview', {
        mode,
        batch_id: selectedBatch,
        categories: selectedCats,
        sicr_ids: selectedIds,
      })
      setPreview(res)
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setBusy(false)
    }
  }

  async function runDelete() {
    setBusy(true)
    try {
      const res = await apiPost<{ deleted: Record<string, number>; snapshot: { name: string } }>('/admin/maintenance/delete', {
        mode,
        batch_id: selectedBatch,
        categories: selectedCats,
        sicr_ids: selectedIds,
        confirm_text: confirmText,
      })
      notify(`Deleted data (auto-snapshot saved: ${res.snapshot.name})`)
      setPreview(null)
      setConfirmText('')
      setSelectedIds([])
      await loadAll()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setBusy(false)
    }
  }

  async function takeSnapshot() {
    setBusy(true)
    try {
      const res = await apiPost<{ name: string }>('/admin/maintenance/snapshots', {})
      notify(`Created snapshot ${res.name}`)
      await loadAll()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setBusy(false)
    }
  }

  async function restoreSnapshot(name: string) {
    if (!window.confirm(`Restore database to snapshot "${name}"? Current data will be overwritten.`)) return
    setBusy(true)
    try {
      await apiPost(`/admin/maintenance/restore/${encodeURIComponent(name)}`, {})
      notify(`Database restored from ${name}`)
      await loadAll()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setBusy(false)
    }
  }

  async function addVendorAlias() {
    if (!newAliasRaw.trim() || !newAliasCanon.trim()) return
    try {
      await apiPost('/owners/vendor-aliases', { alias_raw: newAliasRaw, canonical_supplier: newAliasCanon })
      setNewAliasRaw('')
      setNewAliasCanon('')
      notify('Vendor alias added')
      await loadAll()
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  async function removeVendorAlias(id: number) {
    try {
      await apiDelete(`/owners/vendor-aliases/${id}`)
      notify('Vendor alias removed')
      await loadAll()
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  if (!isAdmin) {
    return <div className="alert alert-danger">Admin role is required to access Data Maintenance.</div>
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {/* Current Counts & Init Mode */}
      <div className="card">
        <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3 className="card-title">2.6 Data Maintenance &amp; Cleanup</h3>
          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5 }}>
            <input type="checkbox" checked={!!ov?.init_mode} onChange={toggleInitMode} />
            <strong>Initialization Mode</strong> (allows Clear All)
          </label>
        </div>
        <div className="card-body">
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
            {Object.entries(ov?.counts || {}).map(([k, v]) => (
              <span key={k} className="badge b-gray mono">{k}: {v}</span>
            ))}
          </div>
          <div className="alert alert-info" style={{ fontSize: 12 }}>
            Safeguards: preview counts first → type <strong>DELETE</strong> → automatic SQLite snapshot created before every delete (one-click restore below). <strong>Users, roles, Change Log, and manual aliases are NEVER deleted.</strong>
          </div>

          <div className="toolbar" style={{ marginTop: 10 }}>
            {(['batch', 'category', 'filter', 'clear_all'] as const).map((m) => (
              <button
                key={m}
                className={`btn btn-sm ${mode === m ? 'btn-primary' : ''}`}
                disabled={m === 'clear_all' && !ov?.init_mode}
                onClick={() => { setMode(m); setPreview(null); setConfirmText('') }}
              >
                {m === 'batch' ? 'By Import Batch' : m === 'category' ? 'By Category' : m === 'filter' ? 'By Filter (SICR)' : 'Clear All'}
              </button>
            ))}
          </div>

          {mode === 'batch' && (
            <div style={{ marginBottom: 10 }}>
              <label className="field-label">Select Import Batch to Undo</label>
              <select style={{ minWidth: 420 }} value={selectedBatch} onChange={(e) => setSelectedBatch(e.target.value)}>
                <option value="">— Select batch —</option>
                {(ov?.batches || []).filter((b) => !b.deleted_at).map((b) => (
                  <option key={b.batch_id} value={b.batch_id}>
                    {b.imported_at} · {b.kind} · {b.filename} ({b.row_count} rows) [{b.batch_id}]
                  </option>
                ))}
              </select>
            </div>
          )}

          {mode === 'category' && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, marginBottom: 10 }}>
              {CATEGORIES.map((c) => (
                <label key={c.key} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12.5 }}>
                  <input
                    type="checkbox"
                    checked={selectedCats.includes(c.key)}
                    onChange={() =>
                      setSelectedCats((prev) =>
                        prev.includes(c.key) ? prev.filter((x) => x !== c.key) : [...prev, c.key]
                      )
                    }
                  />
                  {c.label}
                </label>
              ))}
            </div>
          )}

          {mode === 'filter' && (
            <div style={{ marginBottom: 10 }}>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
                <input type="text" placeholder="SICR contains..." value={filterQ.sicr_q} onChange={(e) => setFilterQ({ ...filterQ, sicr_q: e.target.value })} />
                <input type="text" placeholder="Supplier contains..." value={filterQ.supplier_q} onChange={(e) => setFilterQ({ ...filterQ, supplier_q: e.target.value })} />
                <input type="date" value={filterQ.date_from} onChange={(e) => setFilterQ({ ...filterQ, date_from: e.target.value })} />
                <input type="date" value={filterQ.date_to} onChange={(e) => setFilterQ({ ...filterQ, date_to: e.target.value })} />
                <button className="btn btn-sm" onClick={searchCandidates}>Search</button>
              </div>
              {candidates.length > 0 && (
                <div className="table-wrap" style={{ maxHeight: 200, overflowY: 'auto' }}>
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th style={{ width: 32 }}>
                          <input
                            type="checkbox"
                            checked={selectedIds.length === candidates.length && candidates.length > 0}
                            onChange={(e) => setSelectedIds(e.target.checked ? candidates.map((c) => c.id) : [])}
                          />
                        </th>
                        <th>SICR</th><th>Supplier</th><th>Category</th><th>Batch</th><th>Imported</th>
                      </tr>
                    </thead>
                    <tbody>
                      {candidates.map((c) => (
                        <tr key={c.id}>
                          <td>
                            <input
                              type="checkbox"
                              checked={selectedIds.includes(c.id)}
                              onChange={() =>
                                setSelectedIds((prev) =>
                                  prev.includes(c.id) ? prev.filter((x) => x !== c.id) : [...prev, c.id]
                                )
                              }
                            />
                          </td>
                          <td className="mono">{c.id}</td>
                          <td>{c.supplier}</td>
                          <td>{c.category}</td>
                          <td className="mono muted" style={{ fontSize: 11 }}>{c.import_batch_id || '—'}</td>
                          <td className="mono" style={{ fontSize: 11 }}>{c.created_date}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {mode === 'clear_all' && (
            <div className="alert alert-danger" style={{ marginBottom: 10 }}>
              <strong>Clear All</strong> deletes all SICRs, 12NCs, LTB, EOL, CR, APQP, and SAP data. Users, Change Log, and Aliases are preserved.
            </div>
          )}

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <button className="btn btn-sm" disabled={busy} onClick={runPreview}>Preview Delete Counts</button>
            {preview && (
              <>
                <span className="badge b-amber">
                  Will delete {preview.total} record(s): {Object.entries(preview.counts).filter(([, v]) => v > 0).map(([k, v]) => `${k}=${v}`).join(', ') || 'none'}
                </span>
                <input
                  type="text"
                  style={{ width: 150 }}
                  placeholder="Type DELETE"
                  value={confirmText}
                  onChange={(e) => setConfirmText(e.target.value)}
                />
                <button
                  className="btn btn-sm"
                  style={{ background: 'var(--danger)', color: '#fff', borderColor: 'var(--danger)' }}
                  disabled={busy || confirmText !== 'DELETE' || preview.total === 0}
                  onClick={runDelete}
                >
                  Confirm Delete
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Snapshots */}
      <div className="card">
        <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3 className="card-title">SQLite Snapshots ({ov?.snapshots.length ?? 0})</h3>
          <button className="btn btn-sm" disabled={busy} onClick={takeSnapshot}>Create Snapshot Now</button>
        </div>
        <div className="card-body" style={{ padding: 0 }}>
          <table className="data-table">
            <thead>
              <tr><th>Snapshot File</th><th className="num">Size</th><th>Action</th></tr>
            </thead>
            <tbody>
              {!ov?.snapshots.length ? (
                <tr><td colSpan={3} className="empty-state">No snapshots yet.</td></tr>
              ) : (
                ov.snapshots.map((s) => (
                  <tr key={s.name}>
                    <td className="mono">{s.name}</td>
                    <td className="num mono">{(s.size_bytes / 1024).toFixed(1)} KB</td>
                    <td><button className="btn btn-sm" disabled={busy} onClick={() => restoreSnapshot(s.name)}>Restore</button></td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 2.8 CR Template Anchors & AI Status + 2.7 Vendor Aliases */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header"><h3 className="card-title">2.8 CR Word Template Anchors &amp; AI</h3></div>
          <div className="card-body">
            <div style={{ marginBottom: 8, fontSize: 12.5 }}>
              AI Classification Status:{' '}
              {ov?.ai_configured ? (
                <span className="badge b-green">Configured ({ov.ai_model})</span>
              ) : (
                <span className="badge b-gray">Rule-only fallback (set SICR_AI_BASE_URL &amp; SICR_AI_MODEL)</span>
              )}
            </div>
            <label className="field-label">Affected Item Section / Table Header Anchors (one per line)</label>
            <textarea
              rows={6}
              style={{ width: '100%' }}
              className="mono"
              value={anchorsText}
              onChange={(e) => setAnchorsText(e.target.value)}
            />
            <button className="btn btn-primary btn-sm" style={{ marginTop: 8 }} onClick={saveAnchors}>
              Save Template Anchors
            </button>
          </div>
        </div>

        <div className="card">
          <div className="card-header"><h3 className="card-title">2.7 Vendor Name Aliases ({aliases.length})</h3></div>
          <div className="card-body">
            <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}>
              <input type="text" style={{ flex: 1 }} placeholder="Raw alias (e.g. Acme Co., Ltd)" value={newAliasRaw} onChange={(e) => setNewAliasRaw(e.target.value)} />
              <input type="text" style={{ flex: 1 }} placeholder="Canonical 03 supplier" value={newAliasCanon} onChange={(e) => setNewAliasCanon(e.target.value)} />
              <button className="btn btn-sm btn-primary" onClick={addVendorAlias}>Add</button>
            </div>
            <div style={{ maxHeight: 190, overflowY: 'auto' }}>
              <table className="data-table">
                <thead><tr><th>Alias</th><th>→ Canonical</th><th /></tr></thead>
                <tbody>
                  {!aliases.length ? (
                    <tr><td colSpan={3} className="empty-state">No saved vendor aliases yet.</td></tr>
                  ) : (
                    aliases.map((a) => (
                      <tr key={a.id}>
                        <td>{a.alias_raw}</td>
                        <td style={{ fontWeight: 600 }}>{a.canonical_supplier}</td>
                        <td><button className="btn btn-sm" onClick={() => removeVendorAlias(a.id)}>Delete</button></td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
