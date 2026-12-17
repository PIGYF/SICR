import React, { useEffect, useState } from 'react'
import { apiGet, apiPost } from './api'
import { WordIntakeModal } from './components/WordIntakeModal'
import { ActionsPage } from './pages/ActionsPage'
import { AdminPage } from './pages/AdminPage'
import { ApqpPage } from './pages/ApqpPage'
import { CrPage } from './pages/CrPage'
import { EolPage } from './pages/EolPage'
import { ImportPage } from './pages/ImportPage'
import { KeyViewPage } from './pages/KeyViewPage'
import { LtbPage } from './pages/LtbPage'
import { OwnersPage } from './pages/OwnersPage'
import { SicrDetailPage } from './pages/SicrDetailPage'
import { SupplierPerfPage } from './pages/SupplierPerfPage'
import type { MeUser } from './types'

type PageKey =
  | 'key-view'
  | 'actions'
  | 'cr'
  | 'apqp'
  | 'eol'
  | 'ltb'
  | 'supplier'
  | 'owners'
  | 'import'
  | 'admin'

const NAV_ITEMS: { key: PageKey; label: string }[] = [
  { key: 'key-view', label: 'Key View' },
  { key: 'actions', label: 'Actions' },
  { key: 'cr', label: 'CR' },
  { key: 'apqp', label: 'APQP' },
  { key: 'eol', label: 'EOL' },
  { key: 'ltb', label: 'LTB' },
  { key: 'supplier', label: 'Supplier Perf' },
  { key: 'owners', label: 'Owners' },
  { key: 'import', label: 'Data Import' },
  { key: 'admin', label: 'Admin' },
]

export function App() {
  const [me, setMe] = useState<MeUser | null>(null)
  const [authError, setAuthError] = useState<string | null>(null)
  const [page, setPage] = useState<PageKey>('key-view')
  const [activeSicr, setActiveSicr] = useState<string | null>(null)
  const [showWordModal, setShowWordModal] = useState(false)
  const [toast, setToast] = useState<{ msg: string; isErr: boolean } | null>(null)
  const [devEmail, setDevEmail] = useState('')

  function notify(msg: string, isErr = false) {
    setToast({ msg, isErr })
    setTimeout(() => setToast((cur) => (cur?.msg === msg ? null : cur)), 3800)
  }

  async function loadMe() {
    try {
      const user = await apiGet<MeUser>('/me')
      setMe(user)
      setDevEmail(user.email)
      setAuthError(null)
    } catch (err) {
      setAuthError((err as Error).message)
    }
  }

  useEffect(() => {
    void loadMe()
  }, [])

  async function switchDevUser(email: string) {
    try {
      await apiPost('/dev/switch-user', { email })
      await loadMe()
      setActiveSicr(null)
      notify(`Switched dev user to ${email}`)
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  if (authError) {
    return (
      <div className="page-wrap" style={{ maxWidth: 520, marginTop: 80 }}>
        <div className="card">
          <div className="card-header"><h3 className="card-title">Authentication Required</h3></div>
          <div className="card-body">
            <div className="alert alert-danger">{authError}</div>
            <p className="muted">Please sign in via Philips OMM SSO to access the SICR Management Platform.</p>
          </div>
        </div>
      </div>
    )
  }

  if (!me) {
    return <div className="empty-state" style={{ marginTop: 60 }}>Loading SICR Management Platform...</div>
  }

  const canWordIntake = me.is_admin || me.roles.includes('SICR Coordinator')

  return (
    <div>
      <header className="topbar">
        <div className="topbar-inner">
          <div
            className="brand"
            onClick={() => {
              setActiveSicr(null)
              setPage('key-view')
            }}
          >
            <span className="brand-mark">SI</span>
            <span>SICR Platform</span>
          </div>

          <nav className="nav-tabs">
            {NAV_ITEMS.map((n) => (
              <button
                key={n.key}
                className={`nav-tab ${!activeSicr && page === n.key ? 'active' : ''}`}
                onClick={() => {
                  setActiveSicr(null)
                  setPage(n.key)
                }}
              >
                {n.label}
              </button>
            ))}
          </nav>

          <div className="topbar-right">
            {canWordIntake && (
              <button className="btn btn-primary btn-sm" onClick={() => setShowWordModal(true)}>
                + Word Intake
              </button>
            )}

            {me.auth_mode === 'dev' && (
              <select
                title="Local Dev Mode User Switcher"
                style={{ fontSize: 12, padding: '4px 6px' }}
                value={devEmail}
                onChange={(e) => void switchDevUser(e.target.value)}
              >
                <option value="feng.feng@philips.com">Dev: Feng Feng (Admin)</option>
                <option value="yufeng.zhu@philips.com">Dev: YuFeng Zhu (Admin)</option>
                <option value="viewer.demo@philips.com">Dev: Viewer Demo</option>
              </select>
            )}

            <div className="user-pill" title={`${me.email} (${me.roles.join(', ')})`}>
              <strong>{me.display_name}</strong>
              <span className="badge b-blue">{me.roles[0] || 'Viewer'}{me.roles.length > 1 ? ` +${me.roles.length - 1}` : ''}</span>
            </div>

            {me.auth_mode === 'header' && (
              <a className="btn btn-sm" style={{ textDecoration: 'none' }} href={me.logout_url}>
                Sign Out
              </a>
            )}
          </div>
        </div>
      </header>

      <main className="page-wrap">
        {me.is_viewer_only && (
          <div className="alert alert-info">
            You currently have read-only <strong>Viewer</strong> access. Contact an Admin (<code>feng.feng@philips.com</code> / <code>yufeng.zhu@philips.com</code>) to assign your function role.
          </div>
        )}

        {activeSicr ? (
          <SicrDetailPage
            sicrId={activeSicr}
            me={me}
            onBack={() => setActiveSicr(null)}
            onSelectSicr={(id) => setActiveSicr(id)}
            notify={notify}
          />
        ) : page === 'key-view' ? (
          <KeyViewPage onOpenSicr={(id) => setActiveSicr(id)} notify={notify} />
        ) : page === 'actions' ? (
          <ActionsPage me={me} onOpenSicr={(id) => setActiveSicr(id)} notify={notify} />
        ) : page === 'cr' ? (
          <CrPage onOpenSicr={(id) => setActiveSicr(id)} notify={notify} />
        ) : page === 'apqp' ? (
          <ApqpPage onOpenSicr={(id) => setActiveSicr(id)} notify={notify} />
        ) : page === 'eol' ? (
          <EolPage notify={notify} />
        ) : page === 'ltb' ? (
          <LtbPage notify={notify} />
        ) : page === 'supplier' ? (
          <SupplierPerfPage notify={notify} />
        ) : page === 'owners' ? (
          <OwnersPage onOpenSicr={(id) => setActiveSicr(id)} notify={notify} />
        ) : page === 'import' ? (
          <ImportPage notify={notify} />
        ) : (
          <AdminPage notify={notify} />
        )}
      </main>

      {showWordModal && (
        <WordIntakeModal
          onClose={() => setShowWordModal(false)}
          onCreated={(id) => {
            setShowWordModal(false)
            setActiveSicr(id)
          }}
          notify={notify}
        />
      )}

      {toast && <div className={`toast ${toast.isErr ? 'error' : ''}`}>{toast.msg}</div>}
    </div>
  )
}
