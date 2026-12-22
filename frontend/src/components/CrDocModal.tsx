import React, { useEffect, useState } from 'react'
import { apiGet, apiPost, apiUploadForm } from '../api'

interface CrDocVersion {
  id: number
  version: number
  is_current: boolean
  filename: string
  ai_status: string
  ai_model: string
  ai_summary: string
  linked_sicrs: string[]
  uploaded_by: string
  uploaded_at: string
}

interface CrCheckRow {
  id: number
  sicr_id: string
  nc: string
  raw_token: string
  source_side: string
  compare_status: 'affected' | 'mentioned' | 'missing' | 'extra'
  ai_role: string
  section_hint: string
  evidence: string
  confirm_status: 'pending' | 'confirmed' | 'not_needed'
  confirm_reason: string
  confirmed_by: string
  confirmed_at: string
}

interface Props {
  initialCrId?: string
  initialSicrId?: string
  canEditConfirm: boolean
  onClose: () => void
  onChanged: () => void
  notify: (msg: string, isErr?: boolean) => void
}

function statusBadge(st: CrCheckRow['compare_status']) {
  if (st === 'affected') return <span className="badge b-green">✅ Affected</span>
  if (st === 'mentioned') return <span className="badge b-amber">⚠ Mentioned Only</span>
  if (st === 'missing') return <span className="badge b-red">❌ Missing in CR</span>
  return <span className="badge b-blue">➕ Extra in CR</span>
}

export function CrDocModal({
  initialCrId = '',
  initialSicrId = '',
  canEditConfirm,
  onClose,
  onChanged,
  notify,
}: Props) {
  const [crId, setCrId] = useState(initialCrId)
  const [sicrId] = useState(initialSicrId)
  const [file, setFile] = useState<File | null>(null)
  const [uploading, setUploading] = useState(false)
  const [versions, setVersions] = useState<CrDocVersion[]>([])
  const [checks, setChecks] = useState<CrCheckRow[]>([])
  const [reasons, setReasons] = useState<Record<number, string>>({})

  async function loadDocs(targetCr: string) {
    if (!targetCr.trim()) return
    try {
      const res = await apiGet<{ versions: CrDocVersion[]; active_checks: CrCheckRow[] }>(
        `/crs/${encodeURIComponent(targetCr.trim().toUpperCase())}/documents`
      )
      setVersions(res.versions)
      setChecks(res.active_checks)
    } catch {
      setVersions([])
      setChecks([])
    }
  }

  useEffect(() => {
    if (initialCrId) void loadDocs(initialCrId)
  }, [initialCrId])

  async function handleUpload() {
    if (!file) return
    setUploading(true)
    try {
      const form = new FormData()
      form.append('file', file)
      if (crId.trim()) form.append('cr_id', crId.trim().toUpperCase())
      if (sicrId.trim()) form.append('sicr_id', sicrId.trim())
      const res = await apiUploadForm<{
        cr_id: string
        version: number
        ai_status: string
        counts: { affected: number; mentioned: number; missing: number; extra: number }
      }>('/crs/upload-doc', form)
      setCrId(res.cr_id)
      setFile(null)
      notify(
        `CR ${res.cr_id} v${res.version} uploaded (AI: ${res.ai_status}) — ${res.counts.affected} affected, ${res.counts.mentioned} mentioned, ${res.counts.missing} missing, ${res.counts.extra} extra`
      )
      await loadDocs(res.cr_id)
      onChanged()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setUploading(false)
    }
  }

  async function confirmRow(id: number, status: 'confirmed' | 'not_needed' | 'pending') {
    try {
      await apiPost(`/crs/checks/${id}/confirm`, {
        confirm_status: status,
        reason: reasons[id] || '',
      })
      notify(`Updated check status to ${status}`)
      await loadDocs(crId)
      onChanged()
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  const active = versions.find((v) => v.is_current) || versions[0]

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-box" style={{ maxWidth: 980, width: '95%' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3 className="card-title">
            CR Word Document &amp; AI 12NC Check {crId ? `— ${crId}` : ''}
          </h3>
          <button className="btn btn-sm" onClick={onClose}>Close</button>
        </div>
        <div className="modal-body">
          <div className="card" style={{ marginBottom: 12 }}>
            <div className="card-body">
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'flex-end' }}>
                <div>
                  <label className="field-label">CR Number (optional if in doc)</label>
                  <input
                    type="text"
                    className="mono"
                    style={{ width: 170 }}
                    value={crId}
                    onChange={(e) => setCrId(e.target.value)}
                    placeholder="e.g. CR218796"
                  />
                </div>
                {sicrId && (
                  <div className="muted" style={{ fontSize: 12, paddingBottom: 6 }}>
                    Linked SICR: <strong className="mono">{sicrId}</strong>
                  </div>
                )}
                <div>
                  <label className="field-label">Windchill CR Word (.docx)</label>
                  <input
                    type="file"
                    accept=".docx"
                    onChange={(e) => setFile(e.target.files?.[0] || null)}
                  />
                </div>
                <button className="btn btn-primary btn-sm" disabled={uploading || !file} onClick={handleUpload}>
                  {uploading ? 'Analyzing...' : 'Upload & Check 12NCs'}
                </button>
              </div>
              <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>
                Two-layer check: deterministic rule extraction + template anchor localization (ground truth for presence), followed by AI role classification when available. Missing/mentioned items automatically feed Actions for Coordinator (CC R&amp;D).
              </div>
            </div>
          </div>

          {active && (
            <div className="alert alert-info" style={{ marginBottom: 12 }}>
              <strong>Active v{active.version}</strong> · {active.filename} · Uploaded by {active.uploaded_by} ({active.uploaded_at})
              {' · '}AI Status: <span className={`badge ${active.ai_status === 'ok' ? 'b-green' : 'b-gray'}`}>{active.ai_status}{active.ai_model ? ` (${active.ai_model})` : ''}</span>
              {active.ai_summary && <div style={{ marginTop: 4 }}><strong>AI Summary:</strong> {active.ai_summary}</div>}
            </div>
          )}

          {checks.length > 0 && (
            <div className="table-wrap" style={{ maxHeight: 340, overflowY: 'auto' }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Status</th>
                    <th>12NC / SICR</th>
                    <th>Role / Section</th>
                    <th>Evidence Quote</th>
                    <th>Coordinator Confirm</th>
                  </tr>
                </thead>
                <tbody>
                  {checks.map((ch) => (
                    <tr key={ch.id}>
                      <td>{statusBadge(ch.compare_status)}</td>
                      <td>
                        <div className="mono" style={{ fontWeight: 600 }}>{ch.nc}</div>
                        {ch.sicr_id && <div className="mono muted" style={{ fontSize: 11 }}>{ch.sicr_id}</div>}
                      </td>
                      <td style={{ fontSize: 11.5 }}>
                        {ch.ai_role && <div><strong>{ch.ai_role}</strong></div>}
                        <div className="muted">{ch.section_hint || '—'}</div>
                      </td>
                      <td style={{ fontSize: 11.5, maxWidth: 260 }}>{ch.evidence || '—'}</td>
                      <td>
                        {ch.confirm_status !== 'pending' ? (
                          <div style={{ fontSize: 11.5 }}>
                            <span className={`badge ${ch.confirm_status === 'confirmed' ? 'b-green' : 'b-gray'}`}>
                              {ch.confirm_status === 'not_needed' ? 'Not needed in CR' : 'Confirmed'}
                            </span>
                            {ch.confirm_reason && <div className="muted">{ch.confirm_reason}</div>}
                            <div className="muted">{ch.confirmed_by} · {ch.confirmed_at}</div>
                          </div>
                        ) : canEditConfirm && (ch.compare_status === 'missing' || ch.compare_status === 'mentioned') ? (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                            <input
                              type="text"
                              placeholder="Reason if not needed"
                              value={reasons[ch.id] || ''}
                              onChange={(e) => setReasons({ ...reasons, [ch.id]: e.target.value })}
                            />
                            <div style={{ display: 'flex', gap: 4 }}>
                              <button className="btn btn-sm" onClick={() => confirmRow(ch.id, 'confirmed')}>Confirm</button>
                              <button className="btn btn-sm" onClick={() => confirmRow(ch.id, 'not_needed')}>Not Needed</button>
                            </div>
                          </div>
                        ) : (
                          <span className="muted" style={{ fontSize: 11.5 }}>Pending</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {versions.length > 1 && (
            <div style={{ marginTop: 12 }}>
              <strong style={{ fontSize: 12 }}>Version History ({versions.length})</strong>
              <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>
                {versions.map((v) => (
                  <div key={v.id}>
                    v{v.version} {v.is_current ? '(Active)' : '(Archived)'} · {v.filename} · {v.uploaded_by} · {v.uploaded_at} · AI: {v.ai_status}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
