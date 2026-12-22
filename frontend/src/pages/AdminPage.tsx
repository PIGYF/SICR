import React, { useEffect, useState } from 'react'
import { apiGet, apiPost, apiPut, apiUrl } from '../api'
import { DataMaintenancePanel } from '../components/DataMaintenancePanel'

interface AdminUser {
  id: number
  email: string
  display_name: string
  username: string
  department: string
  bu: string
  roles: string[]
  aliases: string[]
  is_active: boolean
  last_login_at: string | null
}

interface UsersResp {
  is_admin: boolean
  all_roles: string[]
  users: AdminUser[]
}

interface ChangeLogRow {
  id: number
  ts: string
  user: string
  email: string
  obj: string
  field: string
  old: string
  new: string
  reason: string
}

interface Props {
  notify: (msg: string, isErr?: boolean) => void
}

export function AdminPage({ notify }: Props) {
  const [tab, setTab] = useState<'users' | 'audit' | 'maint'>('users')
  const [usersData, setUsersData] = useState<UsersResp | null>(null)
  const [logs, setLogs] = useState<ChangeLogRow[]>([])
  const [editing, setEditing] = useState<AdminUser | null>(null)
  const [editRoles, setEditRoles] = useState<string[]>([])
  const [editAliases, setEditAliases] = useState('')
  const [editActive, setEditActive] = useState(true)
  const [editName, setEditName] = useState('')

  const [showAdd, setShowAdd] = useState(false)
  const [newUser, setNewUser] = useState({ email: '', display_name: '', roles: ['MP'], aliases: '' })
  const [saving, setSaving] = useState(false)

  async function loadUsers() {
    try {
      setUsersData(await apiGet<UsersResp>('/admin/users'))
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  async function loadLogs() {
    try {
      const res = await apiGet<{ rows: ChangeLogRow[] }>('/admin/changelog?limit=300')
      setLogs(res.rows)
    } catch (err) {
      notify((err as Error).message, true)
    }
  }

  useEffect(() => {
    void loadUsers()
    void loadLogs()
  }, [])

  function openEdit(u: AdminUser) {
    setEditing(u)
    setEditName(u.display_name)
    setEditRoles([...u.roles])
    setEditAliases(u.aliases.join(', '))
    setEditActive(u.is_active)
  }

  function toggleRole(list: string[], role: string): string[] {
    return list.includes(role) ? list.filter((r) => r !== role) : [...list, role]
  }

  async function saveEdit() {
    if (!editing) return
    setSaving(true)
    try {
      await apiPut(`/admin/users/${editing.id}`, {
        display_name: editName,
        roles: editRoles.length ? editRoles : ['Viewer'],
        aliases: editAliases.split(',').map((s) => s.trim()).filter(Boolean),
        is_active: editActive,
      })
      notify(`Updated permissions for ${editing.email}`)
      setEditing(null)
      await loadUsers()
      await loadLogs()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  async function handleCreateUser() {
    setSaving(true)
    try {
      await apiPost('/admin/users', {
        email: newUser.email,
        display_name: newUser.display_name,
        roles: newUser.roles.length ? newUser.roles : ['Viewer'],
        aliases: newUser.aliases.split(',').map((s) => s.trim()).filter(Boolean),
        is_active: true,
      })
      notify(`Pre-provisioned user ${newUser.email}`)
      setShowAdd(false)
      setNewUser({ email: '', display_name: '', roles: ['MP'], aliases: '' })
      await loadUsers()
      await loadLogs()
    } catch (err) {
      notify((err as Error).message, true)
    } finally {
      setSaving(false)
    }
  }

  const allRoles = usersData?.all_roles || []

  return (
    <div>
      <div className="toolbar">
        <button className={`btn btn-sm ${tab === 'users' ? 'btn-primary' : ''}`} onClick={() => setTab('users')}>
          Users &amp; Roles ({usersData?.users.length ?? 0})
        </button>
        <button className={`btn btn-sm ${tab === 'audit' ? 'btn-primary' : ''}`} onClick={() => setTab('audit')}>
          QMS Audit Change Log ({logs.length})
        </button>
        {usersData?.is_admin && (
          <button className={`btn btn-sm ${tab === 'maint' ? 'btn-primary' : ''}`} onClick={() => setTab('maint')}>
            Data Maintenance
          </button>
        )}
        <div style={{ flex: 1 }} />
        {tab === 'users' && usersData?.is_admin && (
          <button className="btn btn-sm btn-primary" onClick={() => setShowAdd(true)}>
            + Pre-Provision User
          </button>
        )}
        {tab === 'audit' && (
          <a className="btn btn-sm" style={{ textDecoration: 'none' }} href={apiUrl('/admin/changelog/export')}>
            Export Audit CSV
          </a>
        )}
      </div>

      {tab === 'maint' ? (
        <DataMaintenancePanel isAdmin={!!usersData?.is_admin} notify={notify} />
      ) : tab === 'users' ? (
        <div>
          <div className="alert alert-info">
            <strong>SSO Access Policy:</strong> First-time SSO users are automatically created with read-only <strong>Viewer</strong> access. Admins (<code>feng.feng@philips.com</code>, <code>yufeng.zhu@philips.com</code>) can assign multi-function roles and tracker owner-name aliases here or pre-provision users before their first login.
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Email</th>
                  <th>Display Name</th>
                  <th>Roles</th>
                  <th>Owner Aliases</th>
                  <th>Status</th>
                  <th>Last Login</th>
                  {usersData?.is_admin && <th>Action</th>}
                </tr>
              </thead>
              <tbody>
                {(usersData?.users || []).map((u) => (
                  <tr key={u.id}>
                    <td className="mono">{u.email}</td>
                    <td style={{ fontWeight: 600 }}>{u.display_name}</td>
                    <td>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                        {u.roles.map((r) => (
                          <span key={r} className={`badge ${r === 'Admin' ? 'b-red' : r === 'Viewer' ? 'b-gray' : 'b-blue'}`}>{r}</span>
                        ))}
                      </div>
                    </td>
                    <td className="muted" style={{ fontSize: 12 }}>{u.aliases.join(', ') || '—'}</td>
                    <td>{u.is_active ? <span className="badge b-green">Active</span> : <span className="badge b-red">Disabled</span>}</td>
                    <td className="mono muted" style={{ fontSize: 11.5 }}>{u.last_login_at || 'Never'}</td>
                    {usersData?.is_admin && (
                      <td>
                        <button className="btn btn-sm" onClick={() => openEdit(u)}>Edit Roles</button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr><th>When</th><th>User</th><th>Object</th><th>Field</th><th>Old → New</th><th>Reason</th></tr>
            </thead>
            <tbody>
              {logs.map((l) => (
                <tr key={l.id}>
                  <td className="mono" style={{ fontSize: 11.5 }}>{l.ts}</td>
                  <td>{l.user}</td>
                  <td className="mono">{l.obj}</td>
                  <td>{l.field}</td>
                  <td style={{ fontSize: 12 }}>{l.old || '∅'} → <strong>{l.new || '∅'}</strong></td>
                  <td>{l.reason || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Edit User Modal */}
      {editing && (
        <div className="modal-backdrop" onClick={() => setEditing(null)}>
          <div className="modal-box" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3 className="card-title">Edit Permissions — {editing.email}</h3>
              <button className="btn btn-sm" onClick={() => setEditing(null)}>Close</button>
            </div>
            <div className="modal-body">
              <div style={{ marginBottom: 12 }}>
                <label className="field-label">Display Name</label>
                <input type="text" style={{ width: '100%' }} value={editName} onChange={(e) => setEditName(e.target.value)} />
              </div>
              <div style={{ marginBottom: 12 }}>
                <label className="field-label">Assigned Roles (multi-select)</label>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                  {allRoles.map((r) => (
                    <label key={r} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12.5 }}>
                      <input type="checkbox" checked={editRoles.includes(r)} onChange={() => setEditRoles(toggleRole(editRoles, r))} />
                      {r}
                    </label>
                  ))}
                </div>
              </div>
              <div style={{ marginBottom: 12 }}>
                <label className="field-label">Owner Name Aliases (comma-separated, matches Excel owner columns)</label>
                <input type="text" style={{ width: '100%' }} value={editAliases} onChange={(e) => setEditAliases(e.target.value)} placeholder="e.g. Feng Feng, Feng, Feng" />
              </div>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <input type="checkbox" checked={editActive} onChange={(e) => setEditActive(e.target.checked)} />
                Account Active
              </label>
            </div>
            <div className="modal-foot">
              <button className="btn" onClick={() => setEditing(null)}>Cancel</button>
              <button className="btn btn-primary" disabled={saving} onClick={saveEdit}>Save Permissions</button>
            </div>
          </div>
        </div>
      )}

      {/* Pre-Provision User Modal */}
      {showAdd && (
        <div className="modal-backdrop" onClick={() => setShowAdd(false)}>
          <div className="modal-box" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3 className="card-title">Pre-Provision User by Philips Email</h3>
              <button className="btn btn-sm" onClick={() => setShowAdd(false)}>Close</button>
            </div>
            <div className="modal-body">
              <div style={{ marginBottom: 10 }}>
                <label className="field-label">Philips Email *</label>
                <input type="email" style={{ width: '100%' }} value={newUser.email} onChange={(e) => setNewUser({ ...newUser, email: e.target.value })} placeholder="name.surname@philips.com" />
              </div>
              <div style={{ marginBottom: 10 }}>
                <label className="field-label">Display Name (optional)</label>
                <input type="text" style={{ width: '100%' }} value={newUser.display_name} onChange={(e) => setNewUser({ ...newUser, display_name: e.target.value })} />
              </div>
              <div style={{ marginBottom: 10 }}>
                <label className="field-label">Roles</label>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                  {allRoles.map((r) => (
                    <label key={r} style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12.5 }}>
                      <input
                        type="checkbox"
                        checked={newUser.roles.includes(r)}
                        onChange={() => setNewUser({ ...newUser, roles: toggleRole(newUser.roles, r) })}
                      />
                      {r}
                    </label>
                  ))}
                </div>
              </div>
              <div>
                <label className="field-label">Owner Aliases (comma-separated)</label>
                <input type="text" style={{ width: '100%' }} value={newUser.aliases} onChange={(e) => setNewUser({ ...newUser, aliases: e.target.value })} />
              </div>
            </div>
            <div className="modal-foot">
              <button className="btn" onClick={() => setShowAdd(false)}>Cancel</button>
              <button className="btn btn-primary" disabled={saving || !newUser.email.trim()} onClick={handleCreateUser}>Create User</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
