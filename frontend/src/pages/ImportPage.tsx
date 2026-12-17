import React, { useEffect, useState } from 'react'
import { apiGet, apiUpload } from '../api'

interface ImportLogEntry {
  filename: string
  row_count: number
  warnings: string[]
  imported_by: string
  imported_at: string
}

interface LogsResp {
  can_import: boolean
  can_import_wc: boolean
  logs: Record<string, ImportLogEntry>
}

interface Props {
  notify: (msg: string, isErr?: boolean) => void
}

interface SourceCard {
  key: string
  title: string
  endpoint: string
  desc: string
  accept: string
  wcPerm?: boolean
}

const SOURCES: SourceCard[] = [
  {
    key: 'sicr_excel',
    title: '1. SICR Master Workbook (SICR.xlsx)',
    endpoint: '/imports/sicr-excel',
    desc: 'Imports 03_Open_SICR_List, 05_EOL Inventory Tracking, 06_LTB_Tracking (SZ only, dedup on SICR+Item+PO preserving manual baselines), and 10_Function_Owner.',
    accept: '.xlsx',
  },
  {
    key: 'wc',
    title: '2. Windchill CR Export',
    endpoint: '/imports/windchill',
    desc: 'Syncs CR numbers, affected 12NCs, and 7-node dates. Manual node overrides in the platform are preserved.',
    accept: '.xlsx,.csv',
    wcPerm: true,
  },
  {
    key: 'tm',
    title: '3. Trackmaker (New 12NC / ECN)',
    endpoint: '/imports/trackmaker',
    desc: 'Updates New 12NC and ECN numbers on matching open SICR parts.',
    accept: '.xlsx,.csv',
  },
  {
    key: 'stock',
    title: '4. SAP Stock (SZ Buy Parts)',
    endpoint: '/imports/stock',
    desc: 'Replaces current SZ SAP buy-part stock snapshot used by the EOL coverage engine.',
    accept: '.xlsx,.csv',
  },
  {
    key: 'md04',
    title: '5. SAP MD04 (Demand Forecast)',
    endpoint: '/imports/md04',
    desc: 'Replaces future buy-part demand dates & quantities used for EOL same-day shortage allocation.',
    accept: '.xlsx,.csv',
  },
  {
    key: 'mb51',
    title: '6. SAP MB51 (Goods Receipt 101/102/122)',
    endpoint: '/imports/mb51',
    desc: 'Replaces GR consumption history (102/122 auto-negated) for EOL remaining stock and LTB 12M trend.',
    accept: '.xlsx,.csv',
  },
  {
    key: 'vendor_owner',
    title: '7. Vendor → SQE & Buyer Mapping',
    endpoint: '/imports/vendor-owner',
    desc: 'Bulk maps Supplier Legal Name to SQE Owner and Buyer Owner for existing and future SICRs.',
    accept: '.xlsx,.csv',
  },
]

export function ImportPage({ notify }: Props) {
  const [data, setData] = useState<LogsResp | null>(null)
  const [replaceExisting, setReplaceExisting] = useState(false)
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [lastResult, setLastResult] = useState<{ title: string; summary: string; warnings: string[] } | null>(null)

  async function load() {
    try {
      setData(await apiGet<LogsResp>('/imports/logs'))
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function handleUpload(src: SourceCard, e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    setBusyKey(src.key)
    try {
      const url =
        src.key === 'sicr_excel' && replaceExisting
          ? `${src.endpoint}?replace_existing=true`
          : src.endpoint
      const res = await apiUpload<Record<string, unknown>>(url, file)
      const warnings = Array.isArray(res.warnings) ? (res.warnings as string[]) : []
      setLastResult({
        title: src.title,
        summary: JSON.stringify(res.stats || res),
        warnings,
      })
      notify(`Imported ${file.name} successfully`)
      await load()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setBusyKey(null)
      e.target.value = ''
    }
  }

  return (
    <div>
      <div className="alert alert-info">
        <strong>Excel Re-upload Policy:</strong> Re-uploading <code>SICR.xlsx</code> safely deduplicates <code>06_LTB_Tracking</code> by <strong>(SICR + Item + PO)</strong> and preserves user-maintained LTB baselines. Enable <em>Replace existing SICR rows</em> only when doing a full workbook reset.
      </div>

      {lastResult && (
        <div className="alert alert-ok">
          <div><strong>{lastResult.title}</strong> — {lastResult.summary}</div>
          {lastResult.warnings.length > 0 && (
            <details style={{ marginTop: 6 }}>
              <summary style={{ cursor: 'pointer' }}>{lastResult.warnings.length} data cleaning warning(s)</summary>
              <ul style={{ margin: '6px 0 0 18px', fontSize: 12 }}>
                {lastResult.warnings.slice(0, 30).map((w, i) => <li key={i}>{w}</li>)}
              </ul>
            </details>
          )}
        </div>
      )}

      <div className="grid-2">
        {SOURCES.map((src) => {
          const log = data?.logs?.[src.key]
          const allowed = src.wcPerm ? data?.can_import_wc : data?.can_import
          return (
            <div key={src.key} className="card">
              <div className="card-header">
                <h3 className="card-title">{src.title}</h3>
                {log ? <span className="badge b-green">{log.row_count} rows</span> : <span className="badge b-gray">Not imported</span>}
              </div>
              <div className="card-body">
                <p className="muted" style={{ marginTop: 0, fontSize: 12.5 }}>{src.desc}</p>
                {src.key === 'sicr_excel' && (
                  <label style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10, fontSize: 12 }}>
                    <input type="checkbox" checked={replaceExisting} onChange={(e) => setReplaceExisting(e.target.checked)} />
                    Replace existing open SICR rows on upload (default: append new SICRs + upsert LTB)
                  </label>
                )}
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
                  <div className="muted" style={{ fontSize: 11.5 }}>
                    {log ? `Last: ${log.imported_at} by ${log.imported_by} (${log.filename})` : 'No upload recorded'}
                  </div>
                  <label className={`btn btn-sm ${allowed ? 'btn-primary' : ''}`} style={{ opacity: allowed ? 1 : 0.5, pointerEvents: allowed && !busyKey ? 'auto' : 'none' }}>
                    {busyKey === src.key ? 'Uploading...' : 'Upload File'}
                    <input type="file" accept={src.accept} style={{ display: 'none' }} onChange={(e) => handleUpload(src, e)} />
                  </label>
                </div>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
