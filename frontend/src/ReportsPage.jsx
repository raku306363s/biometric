import { useCallback, useEffect, useState } from 'react'

const todayISO = () => {
  const now = new Date()
  const offset = now.getTimezoneOffset() * 60000
  return new Date(now.getTime() - offset).toISOString().slice(0, 10)
}

const statusClass = status => ({
  Present: 'present',
  'Single punch': 'single',
  Absent: 'absent',
}[status] || '')

function ReportsPage({ devices }) {
  const [view, setView] = useState('daily')
  const [start, setStart] = useState(todayISO())
  const [end, setEnd] = useState(todayISO())
  const [deviceId, setDeviceId] = useState('all')
  const [pin, setPin] = useState('')
  const [includeAbsent, setIncludeAbsent] = useState(false)
  const [page, setPage] = useState(1)

  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const buildParams = useCallback(extra => {
    const params = new URLSearchParams({ start, end })
    if (deviceId !== 'all') params.set('device_id', deviceId)
    if (pin.trim()) params.set('pin', pin.trim())
    if (view === 'door') params.set('log', 'door')
    if (view === 'daily' && includeAbsent) params.set('include_absent', '1')
    Object.entries(extra || {}).forEach(([key, value]) => params.set(key, value))
    return params.toString()
  }, [start, end, deviceId, pin, view, includeAbsent])

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const url = view === 'daily'
        ? `/api/reports/daily/?${buildParams()}`
        : `/api/reports/punches/?${buildParams({ page: String(page), page_size: '200' })}`
      const response = await fetch(url, { cache: 'no-store', credentials: 'same-origin' })
      const body = await response.json()
      if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`)
      setData(body)
      setError('')
    } catch (err) {
      setData(null)
      setError(err.message || 'Unable to load report')
    } finally {
      setLoading(false)
    }
  }, [view, buildParams, page])

  useEffect(() => {
    load()
  }, [load])

  const exportUrl = format => {
    const base = view === 'daily' ? '/api/reports/daily/export/' : '/api/reports/punches/export/'
    return `${base}?${buildParams({ format })}`
  }

  const setRange = days => {
    const endDate = todayISO()
    const startDate = new Date(`${endDate}T00:00:00`)
    startDate.setDate(startDate.getDate() - (days - 1))
    const offset = startDate.getTimezoneOffset() * 60000
    setStart(new Date(startDate.getTime() - offset).toISOString().slice(0, 10))
    setEnd(endDate)
    setPage(1)
  }

  const rows = data?.rows || []
  const summary = data?.summary
  const totalPages = data?.count ? Math.ceil(data.count / (data.page_size || 200)) : 1

  return (
    <>
      <section className="welcome">
        <div>
          <h2>Attendance Reports</h2>
          <p>Daily first-in and last-out per employee, and every punch received from the devices.</p>
        </div>
        <span className="standalone">EXPORT CSV / EXCEL</span>
      </section>

      <section className="section">
        <div className="report-tabs">
          <button className={view === 'daily' ? 'active' : ''} onClick={() => { setView('daily'); setPage(1) }}>
            Daily summary
          </button>
          <button className={view === 'punches' ? 'active' : ''} onClick={() => { setView('punches'); setPage(1) }}>
            All punches
          </button>
          <button className={view === 'door' ? 'active' : ''} onClick={() => { setView('door'); setPage(1) }}>
            Door access
          </button>
        </div>

        <div className="device-toolbar report-toolbar">
          <label>
            From
            <input type="date" value={start} max={end} onChange={e => { setStart(e.target.value); setPage(1) }} />
          </label>
          <label>
            To
            <input type="date" value={end} min={start} onChange={e => { setEnd(e.target.value); setPage(1) }} />
          </label>
          <select value={deviceId} onChange={e => { setDeviceId(e.target.value); setPage(1) }}>
            <option value="all">All devices</option>
            {devices.map(device => (
              <option key={device.id} value={device.id}>{device.name}</option>
            ))}
          </select>
          <input
            type="search"
            placeholder="Device PIN"
            value={pin}
            onChange={e => { setPin(e.target.value); setPage(1) }}
          />
          {view === 'daily' && (
            <label className="checkbox">
              <input type="checkbox" checked={includeAbsent} onChange={e => setIncludeAbsent(e.target.checked)} />
              Show absent
            </label>
          )}
        </div>

        <div className="report-actions">
          <div className="quick-ranges">
            <button className="refresh-button" onClick={() => setRange(1)}>Today</button>
            <button className="refresh-button" onClick={() => setRange(7)}>Last 7 days</button>
            <button className="refresh-button" onClick={() => setRange(30)}>Last 30 days</button>
          </div>
          <div className="quick-ranges">
            <button className="refresh-button" onClick={load} disabled={loading}>
              {loading ? 'Loading...' : '↻ Refresh'}
            </button>
            <a className="refresh-button export-button" href={exportUrl('csv')}>⇩ CSV</a>
            <a className="refresh-button export-button" href={exportUrl('xlsx')}>⇩ Excel</a>
          </div>
        </div>

        {error && <div className="api-error">Report error: {error}</div>}

        {view === 'daily' && summary && (
          <section className="stats-grid device-summary">
            <div className="stat-card">
              <div className="stat-label">Employees with punches</div>
              <div className="stat-value">{summary.employees}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Present (2+ punches)</div>
              <div className="stat-value online-number">{summary.present}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Single punch only</div>
              <div className="stat-value">{summary.single_punch}</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Absent</div>
              <div className="stat-value offline-number">{includeAbsent ? summary.absent : '—'}</div>
            </div>
          </section>
        )}

        <div className="table-wrap">
          {view === 'daily' ? (
            <table>
              <thead>
                <tr>
                  <th>DATE</th><th>PIN</th><th>NAME</th><th>EMPLOYEE CODE</th><th>STATUS</th>
                  <th>FIRST PUNCH</th><th>LAST PUNCH</th><th>HOURS</th><th>PUNCHES</th><th>DEVICES</th>
                </tr>
              </thead>
              <tbody>
                {loading && rows.length === 0 && <tr><td colSpan="10">Loading report...</td></tr>}
                {!loading && !error && rows.length === 0 && <tr><td colSpan="10">No attendance in this period.</td></tr>}
                {rows.map(row => (
                  <tr key={`${row.date}-${row.employee_pin}`}>
                    <td>{row.date}</td>
                    <td><strong>{row.employee_pin}</strong></td>
                    <td>{row.name || '—'}</td>
                    <td>{row.employee_code || '—'}</td>
                    <td><span className={`attendance-status ${statusClass(row.status)}`}>{row.status}</span></td>
                    <td>{row.first_punch || '—'}</td>
                    <td>{row.last_punch || '—'}</td>
                    <td>{row.worked || '—'}</td>
                    <td>{row.punch_count}</td>
                    <td>{row.devices || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>DATE</th><th>TIME</th><th>PIN</th><th>NAME</th><th>EMPLOYEE CODE</th>
                  <th>DEVICE</th><th>VERIFIED BY</th><th>RECEIVED</th>
                </tr>
              </thead>
              <tbody>
                {loading && rows.length === 0 && <tr><td colSpan="8">Loading punches...</td></tr>}
                {!loading && !error && rows.length === 0 && <tr><td colSpan="8">No punches in this period.</td></tr>}
                {rows.map(row => (
                  <tr key={row.id}>
                    <td>{row.date}</td>
                    <td><strong>{row.time}</strong></td>
                    <td>{row.employee_pin}</td>
                    <td>{row.name || '—'}</td>
                    <td>{row.employee_code || '—'}</td>
                    <td>{row.device_name}</td>
                    <td>{row.verify || '—'}</td>
                    <td>{row.received_at}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {view !== 'daily' && data && totalPages > 1 && (
          <div className="pager">
            <button className="refresh-button" disabled={page <= 1 || loading} onClick={() => setPage(page - 1)}>← Previous</button>
            <span>Page {page} of {totalPages} · {data.count} punches</span>
            <button className="refresh-button" disabled={page >= totalPages || loading} onClick={() => setPage(page + 1)}>Next →</button>
          </div>
        )}

        <p className="page-note">
          {view === 'door' && 'Entries at devices set to door access only. They do not count as attendance. '}
          Days run midnight to midnight (India time). The devices send the same state for every punch,
          so the first punch of the day is treated as in and the last as out. Ranges are limited to 92 days.
        </p>
      </section>
    </>
  )
}

export default ReportsPage
