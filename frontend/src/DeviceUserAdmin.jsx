import { useCallback, useEffect, useState } from 'react'

const PRIVILEGES = [
  ['0', 'User'],
  ['2', 'Enroller'],
  ['6', 'Manager'],
  ['14', 'Administrator'],
]

const privilegeLabel = value => (PRIVILEGES.find(([key]) => key === String(value)) || [null, value || '—'])[1]

const STATUS_TEXT = {
  PENDING: 'Waiting for device',
  SENT: 'Sent, waiting for result',
  ACKNOWLEDGED: 'Done',
  VERIFIED: 'Done',
  FAILED: 'Failed',
}

async function postJson(url, body, csrfToken) {
  const response = await fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify(body),
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`)
  return data
}

/**
 * Add / edit / delete panel. `action` is null or
 * { mode: 'add' | 'edit' | 'delete', user?: deviceUser }.
 */
export function DeviceUserForm({ action, devices, csrfToken, onClose, onQueued }) {
  const user = action?.user
  const [deviceId, setDeviceId] = useState('')
  const [pin, setPin] = useState('')
  const [name, setName] = useState('')
  const [privilege, setPrivilege] = useState('0')
  const [card, setCard] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPin, setConfirmPin] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!action) return
    setDeviceId(user ? String(user.device_id) : 'all')
    setPin(user?.pin || '')
    setName(user?.name || '')
    setPrivilege(user?.privilege || '0')
    setCard(user?.card_number || '')
    setPassword('')
    setConfirmPin('')
    setError('')
  }, [action, user])

  if (!action) return null

  const isDelete = action.mode === 'delete'

  const submit = async event => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = isDelete
        ? await postJson('/api/device-users/delete/', { device_id: deviceId, pin, confirm_pin: confirmPin }, csrfToken)
        : await postJson('/api/device-users/save/', {
          device_id: deviceId, pin, name, privilege, card_number: card, password,
        }, csrfToken)
      onQueued?.(result.changes || [])
      onClose()
    } catch (err) {
      setError(err.message || 'Unable to queue the change')
    } finally {
      setBusy(false)
    }
  }

  const title = { add: 'Add user to device', edit: `Edit user ${pin}`, delete: `Delete user ${pin}` }[action.mode]

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal-card" onClick={e => e.stopPropagation()} onSubmit={submit}>
        <h2>{title}</h2>

        {isDelete ? (
          <>
            <p className="danger-text">
              This removes <strong>{user?.name || pin}</strong> (PIN {pin}) and their fingerprints from the device.
              Attendance already received is kept. This cannot be undone from the portal: the person would have to enrol again on the device.
            </p>
            <label>Device
              <select value={deviceId} onChange={e => setDeviceId(e.target.value)}>
                <option value="all">Every device that has this PIN</option>
                {devices.map(device => <option key={device.id} value={device.id}>{device.name}</option>)}
              </select>
            </label>
            <label><span>Type the PIN <strong>{pin}</strong> to confirm</span>
              <input value={confirmPin} onChange={e => setConfirmPin(e.target.value)} autoFocus />
            </label>
          </>
        ) : (
          <>
            <label>Device
              <select value={deviceId} onChange={e => setDeviceId(e.target.value)}>
                <option value="all">All devices</option>
                {devices.map(device => <option key={device.id} value={device.id}>{device.name}</option>)}
              </select>
            </label>
            <label>PIN
              <input value={pin} onChange={e => setPin(e.target.value)} disabled={action.mode === 'edit'} maxLength={24} required />
            </label>
            <label>Name
              <input value={name} onChange={e => setName(e.target.value)} maxLength={24} />
            </label>
            <label>Privilege
              <select value={privilege} onChange={e => setPrivilege(e.target.value)}>
                {PRIVILEGES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
            <label>Card number
              <input value={card} onChange={e => setCard(e.target.value)} inputMode="numeric" maxLength={20} />
            </label>
            <label>Device password (digits, optional)
              <input
                type="password"
                value={password}
                onChange={e => setPassword(e.target.value)}
                inputMode="numeric"
                maxLength={8}
                autoComplete="new-password"
                placeholder={action.mode === 'edit' ? 'Leave empty to keep the current one' : ''}
              />
            </label>
            {action.mode === 'add' && (
              <p className="page-note">Fingerprints and faces still have to be enrolled on the device itself.</p>
            )}
          </>
        )}

        {error && <div className="api-error">{error}</div>}

        <div className="modal-actions">
          <button type="button" className="refresh-button" onClick={onClose}>Cancel</button>
          <button
            type="submit"
            className={isDelete ? 'danger-button' : 'primary-button'}
            disabled={busy || (isDelete && confirmPin !== pin)}
          >
            {busy ? 'Sending...' : isDelete ? 'Delete from device' : 'Save to device'}
          </button>
        </div>
        <p className="page-note">The change is sent the next time the device checks in (about 30 seconds).</p>
      </form>
    </div>
  )
}

export function DeviceUserChanges({ csrfToken, isAdmin, refreshKey, onApplied }) {
  const [changes, setChanges] = useState([])
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const response = await fetch('/api/device-user-changes/', { cache: 'no-store', credentials: 'same-origin' })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`)
      setChanges(previous => {
        const wasOpen = previous.some(c => ['PENDING', 'SENT'].includes(c.status))
        const nowOpen = data.changes.some(c => ['PENDING', 'SENT'].includes(c.status))
        if (wasOpen && !nowOpen) onApplied?.()
        return data.changes
      })
      setError('')
    } catch (err) {
      setError(err.message || 'Unable to load changes')
    }
  }, [onApplied])

  useEffect(() => {
    load()
    const timer = setInterval(load, 10000)
    return () => clearInterval(timer)
  }, [load, refreshKey])

  const cancel = async change => {
    try {
      await postJson(`/api/device-user-changes/${change.id}/cancel/`, {}, csrfToken)
      load()
    } catch (err) {
      setError(err.message)
    }
  }

  const describe = change => {
    if (change.action === 'DELETE') return `Delete ${change.old_name || ''}`.trim()
    const parts = []
    if (!change.old_name && !change.old_card_number && !change.old_privilege) parts.push('Add')
    if (change.old_name !== change.new_name) parts.push(`Name: ${change.old_name || '—'} → ${change.new_name || '—'}`)
    if (change.old_card_number !== change.new_card_number) parts.push(`Card: ${change.old_card_number || '—'} → ${change.new_card_number || '—'}`)
    if (change.old_privilege !== change.new_privilege) parts.push(`Privilege: ${privilegeLabel(change.old_privilege)} → ${privilegeLabel(change.new_privilege)}`)
    if (change.password_changed) parts.push('Password changed')
    return parts.join(' · ') || 'Save (no visible change)'
  }

  return (
    <section className="section">
      <div className="section-heading">
        <div>
          <h2>Device User Changes</h2>
          <p>Changes sent from this portal and what the device answered. Refreshes every 10 seconds.</p>
        </div>
        <button className="refresh-button" onClick={load}>↻ Refresh</button>
      </div>
      {error && <div className="api-error">{error}</div>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>WHEN</th><th>DEVICE</th><th>PIN</th><th>CHANGE</th><th>BY</th><th>STATUS</th><th></th></tr>
          </thead>
          <tbody>
            {changes.length === 0 && <tr><td colSpan="7">No changes yet.</td></tr>}
            {changes.map(change => (
              <tr key={change.id}>
                <td>{new Date(change.created_at).toLocaleString('en-IN')}</td>
                <td>{change.device_name}</td>
                <td><strong>{change.pin}</strong></td>
                <td>{describe(change)}</td>
                <td>{change.requested_by}</td>
                <td>
                  <span className={`attendance-status ${{ ACKNOWLEDGED: 'present', FAILED: 'absent' }[change.status] || 'single'}`}>
                    {STATUS_TEXT[change.status] || change.status}
                  </span>
                  {change.status === 'FAILED' && change.result_message && (
                    <div className="change-note">{change.result_message}</div>
                  )}
                </td>
                <td>
                  {isAdmin && change.status === 'PENDING' && (
                    <button className="refresh-button small-button" onClick={() => cancel(change)}>Cancel</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export { privilegeLabel }
