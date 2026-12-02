import { useCallback, useEffect, useState } from 'react'

function EmployeeCodesEditor({ devices, csrfToken, canEdit, onChanged }) {
  const [users, setUsers] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  const [search, setSearch] = useState('')
  const [deviceFilter, setDeviceFilter] = useState('all')
  const [onlyUnmapped, setOnlyUnmapped] = useState(true)
  const [allDevices, setAllDevices] = useState(true)
  const [drafts, setDrafts] = useState({})
  const [selected, setSelected] = useState({})

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const params = new URLSearchParams()
      if (deviceFilter !== 'all') params.set('device_id', deviceFilter)
      if (search.trim()) params.set('search', search.trim())
      if (onlyUnmapped) params.set('mapping', 'unmapped')
      const response = await fetch(`/api/device-users/?${params.toString()}`, {
        cache: 'no-store',
        credentials: 'same-origin',
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`)
      setUsers(data.device_users || [])
      setTotal(data.count || 0)
      setSelected({})
      setError('')
    } catch (err) {
      setError(err.message || 'Unable to load device users')
    } finally {
      setLoading(false)
    }
  }, [deviceFilter, search, onlyUnmapped])

  useEffect(() => {
    load()
  }, [load])

  const post = async (url, body) => {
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

  const run = async (action, successText) => {
    setBusy(true)
    setMessage('')
    try {
      const result = await action()
      setMessage(typeof successText === 'function' ? successText(result) : successText)
      await load()
      onChanged?.()
    } catch (err) {
      setMessage(err.message || 'Unable to save')
    } finally {
      setBusy(false)
    }
  }

  const rowKey = user => `${user.device_id}-${user.pin}`

  const saveRow = user => {
    const code = (drafts[rowKey(user)] ?? user.employee_code ?? '').trim()
    if (!code) {
      setMessage(`Enter an employee code for PIN ${user.pin}.`)
      return
    }
    run(
      () => post('/api/employee-mappings/save/', {
        device_id: allDevices ? 'all' : user.device_id,
        device_pin: user.pin,
        employee_code: code,
      }),
      `Saved ${code} for PIN ${user.pin}.`,
    )
  }

  const removeRow = user => {
    if (!user.mapping_id) return
    if (!window.confirm(`Remove employee code ${user.employee_code} from PIN ${user.pin} on ${user.device_name}?`)) return
    run(
      () => post(`/api/employee-mappings/${user.mapping_id}/delete/`, {}),
      `Removed the employee code from PIN ${user.pin}.`,
    )
  }

  const describe = result => {
    const skipped = result.skipped?.length
      ? ` ${result.skipped.length} skipped: ${result.skipped.map(s => s.reason).join(' ')}`
      : ''
    return `Employee code set to the device PIN for ${result.updated} user(s).${skipped}`
  }

  const useSelectedPins = () => {
    const items = users
      .filter(user => selected[rowKey(user)])
      .map(user => ({ device_id: user.device_id, device_pin: user.pin }))
    if (items.length === 0) return
    run(() => post('/api/employee-mappings/use-pin/', { items }), describe)
  }

  const useAllUnmapped = () => {
    const where = deviceFilter === 'all' ? 'all devices' : 'this device'
    if (!window.confirm(`Set employee code = device PIN for every user on ${where} who has no employee code yet? Existing codes are not changed.`)) return
    run(
      () => post('/api/employee-mappings/use-pin/', { all_unmapped: true, device_id: deviceFilter }),
      describe,
    )
  }

  const selectedCount = Object.values(selected).filter(Boolean).length
  const allVisibleSelected = users.length > 0 && users.every(user => selected[rowKey(user)])

  return (
    <section className="section">
      <div className="section-heading">
        <div>
          <h2>Set Employee Codes</h2>
          <p>
            Give each device PIN its employee code. Reports show this code.
            {' '}{total} user(s) {onlyUnmapped ? 'without a code' : 'listed'}.
          </p>
        </div>
        <button className="refresh-button" onClick={load} disabled={loading}>
          {loading ? 'Refreshing...' : '↻ Refresh'}
        </button>
      </div>

      <div className="device-toolbar report-toolbar">
        <input
          type="search"
          placeholder="Search PIN, name or card number"
          value={search}
          onChange={e => setSearch(e.target.value)}
        />
        <select value={deviceFilter} onChange={e => setDeviceFilter(e.target.value)}>
          <option value="all">All devices</option>
          {devices.map(device => (
            <option key={device.id} value={device.id}>{device.name}</option>
          ))}
        </select>
        <label className="checkbox">
          <input type="checkbox" checked={onlyUnmapped} onChange={e => setOnlyUnmapped(e.target.checked)} />
          Only users without a code
        </label>
        {canEdit && (
          <label className="checkbox">
            <input type="checkbox" checked={allDevices} onChange={e => setAllDevices(e.target.checked)} />
            Save on every device with this PIN
          </label>
        )}
      </div>

      {canEdit && (
        <div className="report-actions">
          <div className="quick-ranges">
            <button className="refresh-button" disabled={busy || selectedCount === 0} onClick={useSelectedPins}>
              Use PIN as code for selected ({selectedCount})
            </button>
            <button className="refresh-button" disabled={busy} onClick={useAllUnmapped}>
              Use PIN as code for everyone without a code
            </button>
          </div>
        </div>
      )}

      {!canEdit && <p className="page-note">Only HR and Administrators can change employee codes.</p>}
      {message && <div className="page-note mapping-message">{message}</div>}
      {error && <div className="api-error">Device users error: {error}</div>}

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {canEdit && (
                <th>
                  <input
                    type="checkbox"
                    aria-label="Select all"
                    checked={allVisibleSelected}
                    onChange={e => {
                      const next = {}
                      if (e.target.checked) users.forEach(user => { next[rowKey(user)] = true })
                      setSelected(next)
                    }}
                  />
                </th>
              )}
              <th>DEVICE</th><th>DEVICE PIN</th><th>NAME</th><th>EMPLOYEE CODE</th><th>STATUS</th>
              {canEdit && <th></th>}
            </tr>
          </thead>
          <tbody>
            {loading && users.length === 0 && <tr><td colSpan="7">Loading device users...</td></tr>}
            {!loading && !error && users.length === 0 && (
              <tr><td colSpan="7">{onlyUnmapped ? 'Every device user has an employee code.' : 'No device users found.'}</td></tr>
            )}
            {users.map(user => {
              const key = rowKey(user)
              const value = drafts[key] ?? user.employee_code ?? ''
              return (
                <tr key={key}>
                  {canEdit && (
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Select ${user.pin}`}
                        checked={!!selected[key]}
                        onChange={e => setSelected({ ...selected, [key]: e.target.checked })}
                      />
                    </td>
                  )}
                  <td>{user.device_name}</td>
                  <td><strong>{user.pin}</strong></td>
                  <td>{user.name || '—'}</td>
                  <td>
                    {canEdit ? (
                      <input
                        className="code-input"
                        value={value}
                        placeholder={user.pin}
                        onChange={e => setDrafts({ ...drafts, [key]: e.target.value })}
                        onKeyDown={e => { if (e.key === 'Enter') saveRow(user) }}
                      />
                    ) : (value || '—')}
                  </td>
                  <td>
                    {user.mapping_status
                      ? <span className={`mapping-status ${user.mapping_status.toLowerCase()}`}>{user.mapping_status}</span>
                      : <span className="mapping-status">NONE</span>}
                  </td>
                  {canEdit && (
                    <td className="row-actions">
                      <button className="refresh-button" disabled={busy} onClick={() => setDrafts({ ...drafts, [key]: user.pin })}>
                        Same as PIN
                      </button>
                      <button className="refresh-button" disabled={busy} onClick={() => saveRow(user)}>
                        Save
                      </button>
                      {user.mapping_id && (
                        <button className="refresh-button" disabled={busy} onClick={() => removeRow(user)}>
                          Remove
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="page-note">
        Up to 500 users are shown at a time. An employee code can only be used once per device.
      </p>
    </section>
  )
}

export default EmployeeCodesEditor
