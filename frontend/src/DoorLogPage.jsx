import { useCallback, useEffect, useState } from 'react'

const todayISO = () => {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

const STATE_TEXT = {
  OPENED: ['Open', 'late-number'],
  CLOSED: ['Closed', 'online-number'],
  FORCED: ['Forced open', 'late-number'],
  HELD_OPEN: ['Held open', 'late-number'],
}

const since = value => new Date(value).toLocaleString('en-IN', {
  day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
})

export default function DoorLogPage({ devices }) {
  const [start, setStart] = useState(todayISO())
  const [end, setEnd] = useState(todayISO())
  const [deviceId, setDeviceId] = useState('all')
  const [doorOnly, setDoorOnly] = useState(false)
  const [page, setPage] = useState(1)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const params = new URLSearchParams({ start, end, page: String(page) })
      if (deviceId !== 'all') params.set('device_id', deviceId)
      if (doorOnly) params.set('events', 'door')
      const response = await fetch(`/api/door-log/?${params}`, { cache: 'no-store', credentials: 'same-origin' })
      const body = await response.json()
      if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`)
      setData(body)
      setError('')
    } catch (err) {
      setError(err.message || 'Unable to load the door log')
    } finally {
      setLoading(false)
    }
  }, [start, end, deviceId, doorOnly, page])

  useEffect(() => {
    load()
    const timer = setInterval(load, 30000)
    return () => clearInterval(timer)
  }, [load])

  const filter = setter => event => { setter(event.target.value); setPage(1) }
  const rows = data?.rows || []
  const totalPages = data ? Math.min(Math.max(Math.ceil(data.count / data.page_size), 1), 100) : 1

  return (
    <>
      <section className="welcome">
        <div>
          <h2>Door Log</h2>
          <p>Who was let in, and when each door was unlocked, opened, closed, held open or forced.</p>
        </div>
        <span className="standalone">REFRESHES EVERY 30 S</span>
      </section>

      <section className="stats-grid device-summary">
        {(data?.doors || []).map(door => {
          const [text, className] = STATE_TEXT[door.state] || ['No sensor data', '']
          return (
            <div className="stat-card" key={door.device_id}>
              <div className="stat-label">{door.device_name}</div>
              <div className={`detail-value ${className}`}>{text}</div>
              <div className="stat-note">
                {door.since ? `Last reported ${since(door.since)}` : 'No open or closed event received yet'}
              </div>
            </div>
          )
        })}
        <div className="stat-card">
          <div className="stat-label">Forced or held open</div>
          <div className={`detail-value ${data?.alerts ? 'late-number' : ''}`}>{data?.alerts ?? '—'}</div>
          <div className="stat-note">In the selected dates</div>
        </div>
      </section>

      <section className="section">
        <div className="device-toolbar report-toolbar">
          <label>From<input type="date" value={start} max={end} onChange={filter(setStart)} /></label>
          <label>To<input type="date" value={end} min={start} onChange={filter(setEnd)} /></label>
          <select value={deviceId} onChange={filter(setDeviceId)}>
            <option value="all">All doors</option>
            {devices.map(device => <option key={device.id} value={device.id}>{device.name}</option>)}
          </select>
          <label className="checkbox">
            <input type="checkbox" checked={doorOnly} onChange={e => { setDoorOnly(e.target.checked); setPage(1) }} />
            Door events only
          </label>
          <button className="refresh-button" onClick={load} disabled={loading}>{loading ? 'Loading...' : '↻ Refresh'}</button>
        </div>

        {error && <div className="api-error">Door log error: {error}</div>}

        <div className="table-wrap">
          <table>
            <thead><tr><th>DATE</th><th>TIME</th><th>DOOR</th><th>EVENT</th><th>VERIFIED BY</th></tr></thead>
            <tbody>
              {!loading && !error && rows.length === 0 && <tr><td colSpan="5">Nothing recorded in this period.</td></tr>}
              {rows.map(row => (
                <tr key={row.id}>
                  <td>{row.date}</td>
                  <td><strong>{row.time}</strong></td>
                  <td>{row.device_name}</td>
                  <td>{row.alert ? <span className="attendance-status absent">{row.label}</span> : row.label}</td>
                  <td>{row.detail || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {totalPages > 1 && (
          <div className="pager">
            <button className="refresh-button" disabled={page <= 1 || loading} onClick={() => setPage(page - 1)}>← Previous</button>
            <span>Page {page} of {totalPages}</span>
            <button className="refresh-button" disabled={page >= totalPages || loading} onClick={() => setPage(page + 1)}>Next →</button>
          </div>
        )}

        <p className="page-note">
          Lock and exit button events come from the entrance terminal. Opened, closed, forced and held open also
          need a door sensor wired to it. The eSSL X990 doors show only who was let in.
        </p>
      </section>
    </>
  )
}
