import React, { useState } from 'react'
import { apiPost, apiUpload } from '../api'

interface WordPreview {
  child_id: string
  parent_uid: string
  site: string
  supplier: string
  category: string
  description: string
  sicr_date: string
  ltb: string
  ltb_due: string | null
  ltb_evidence: string
  parts: { nc: string; name: string }[]
  eol_relations: { mpn: string; nc: string; usage: number }[]
  duplicate: boolean
  missing_fields: string[]
}

interface Props {
  onClose: () => void
  onCreated: (sicrId: string) => void
  notify: (msg: string, isErr?: boolean) => void
}

export function WordIntakeModal({ onClose, onCreated, notify }: Props) {
  const [loading, setLoading] = useState(false)
  const [preview, setPreview] = useState<WordPreview | null>(null)
  const [form, setForm] = useState({
    child_id: '',
    parent_uid: '',
    site: 'SY',
    supplier: '',
    category: 'EOL',
    description: '',
    sicr_date: new Date().toISOString().slice(0, 10),
    ltb: 'Checking',
    ltb_due: '',
  })
  const [parts, setParts] = useState<{ nc: string; name: string }[]>([])
  const [rels, setRels] = useState<{ mpn: string; nc: string; usage: number }[]>([])

  async function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    setLoading(true)
    try {
      const p = await apiUpload<WordPreview>('/word-intake/preview', file)
      setPreview(p)
      setForm({
        child_id: p.child_id || '',
        parent_uid: p.parent_uid || '',
        site: p.site || 'SY',
        supplier: p.supplier || '',
        category: p.category || 'Checking',
        description: p.description || '',
        sicr_date: p.sicr_date || new Date().toISOString().slice(0, 10),
        ltb: p.ltb || 'Checking',
        ltb_due: p.ltb_due || '',
      })
      setParts(p.parts || [])
      setRels(p.eol_relations || [])
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setLoading(false)
    }
  }

  async function handleCreate() {
    if (!form.child_id.trim()) {
      notify('Child SICR Number is required', true)
      return
    }
    setLoading(true)
    try {
      const res = await apiPost<{ id: string }>('/word-intake/create', {
        ...form,
        ltb_due: form.ltb_due || null,
        parts: parts.filter((p) => p.nc.trim()),
        eol_relations: rels,
      })
      notify(`Created SICR ${res.id}`)
      onCreated(res.id)
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-box" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3 className="card-title">New SICR from Supplier Word (.docx)</h3>
          <button className="btn btn-sm" onClick={onClose}>Close</button>
        </div>
        <div className="modal-body">
          <div style={{ marginBottom: 14 }}>
            <label className="field-label">Upload Philips SICR Notification (.docx)</label>
            <input type="file" accept=".docx" onChange={onFile} disabled={loading} />
            <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>
              Parses SICR ID, Supplier, Description, 12NC buy parts, LTB evidence, and EOL component relations.
            </div>
          </div>

          {preview?.duplicate && (
            <div className="alert alert-danger">
              SICR <strong>{preview.child_id}</strong> already exists in database. Change Child SICR Number before creating.
            </div>
          )}
          {preview?.ltb_evidence && (
            <div className="alert alert-info">
              <strong>LTB evidence detected:</strong> {preview.ltb_evidence}
            </div>
          )}

          <div className="grid-2">
            <div>
              <label className="field-label">Child SICR Number *</label>
              <input
                type="text"
                style={{ width: '100%' }}
                value={form.child_id}
                onChange={(e) => setForm({ ...form, child_id: e.target.value })}
                placeholder="SICR20260421001SY1"
              />
            </div>
            <div>
              <label className="field-label">Parent SICR UID</label>
              <input
                type="text"
                style={{ width: '100%' }}
                value={form.parent_uid}
                onChange={(e) => setForm({ ...form, parent_uid: e.target.value })}
                placeholder="SICR20260421001"
              />
            </div>
            <div>
              <label className="field-label">Supplier Legal Name</label>
              <input
                type="text"
                style={{ width: '100%' }}
                value={form.supplier}
                onChange={(e) => setForm({ ...form, supplier: e.target.value })}
              />
            </div>
            <div>
              <label className="field-label">Category</label>
              <input
                type="text"
                style={{ width: '100%' }}
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
              />
            </div>
            <div>
              <label className="field-label">Site / CRB Owner</label>
              <select
                style={{ width: '100%' }}
                value={form.site}
                onChange={(e) => setForm({ ...form, site: e.target.value })}
              >
                <option value="SY">SY (Suzhou)</option>
                <option value="HFA">HFA</option>
                <option value="SVC">Service</option>
              </select>
            </div>
            <div>
              <label className="field-label">Notification Date</label>
              <input
                type="date"
                style={{ width: '100%' }}
                value={form.sicr_date}
                onChange={(e) => setForm({ ...form, sicr_date: e.target.value })}
              />
            </div>
            <div>
              <label className="field-label">If LTB</label>
              <select
                style={{ width: '100%' }}
                value={form.ltb}
                onChange={(e) => setForm({ ...form, ltb: e.target.value })}
              >
                <option value="Checking">Checking</option>
                <option value="Y">Y</option>
                <option value="N">N</option>
              </select>
            </div>
            <div>
              <label className="field-label">LTB Due Date</label>
              <input
                type="date"
                style={{ width: '100%' }}
                value={form.ltb_due}
                onChange={(e) => setForm({ ...form, ltb_due: e.target.value })}
              />
            </div>
          </div>

          <div style={{ marginTop: 10 }}>
            <label className="field-label">Description of the Change (English / Chinese supported)</label>
            <textarea
              rows={3}
              style={{ width: '100%' }}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
          </div>

          <div style={{ marginTop: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <label className="field-label" style={{ margin: 0 }}>Impacted 12NC Buy Parts ({parts.length})</label>
              <button
                className="btn btn-sm"
                onClick={() => setParts([...parts, { nc: '', name: '' }])}
              >
                + Add 12NC
              </button>
            </div>
            {parts.map((p, idx) => (
              <div key={idx} style={{ display: 'flex', gap: 6, marginBottom: 6 }}>
                <input
                  type="text"
                  className="mono"
                  placeholder="12-digit 12NC"
                  value={p.nc}
                  style={{ width: 150 }}
                  onChange={(e) => {
                    const next = [...parts]
                    next[idx] = { ...p, nc: e.target.value }
                    setParts(next)
                  }}
                />
                <input
                  type="text"
                  placeholder="Part Description"
                  value={p.name}
                  style={{ flex: 1 }}
                  onChange={(e) => {
                    const next = [...parts]
                    next[idx] = { ...p, name: e.target.value }
                    setParts(next)
                  }}
                />
                <button
                  className="btn btn-sm"
                  onClick={() => setParts(parts.filter((_, i) => i !== idx))}
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={loading || !form.child_id.trim()} onClick={handleCreate}>
            {loading ? 'Processing...' : 'Create SICR'}
          </button>
        </div>
      </div>
    </div>
  )
}
