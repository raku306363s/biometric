import { useCallback, useEffect, useState } from 'react'

const todayISO = () => {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

const formatLate = minutes => {
  if (!minutes) return ''
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return h ? `${h}h ${m}m late` : `${m} min late`
}

function AttendancePage({ devices }) {
  const [date, setDate] = useState(todayISO())
  const [deviceId, setDeviceId] = useState('all')
  const [view, setView] = useState('present')
  const [search, setSearch] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [autoRefresh, setAutoRefresh] = useState(true)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const params = new URLSearchParams({ date })
      if (deviceId !== 'all') params.set('device_id', deviceId)
      const response = await fetch(`/api/attendance/today/?${params.toString()}`, {
        cache: 'no-store',
        credentials: 'same-origin',
      })
      const body = await response.json()
      if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`)
      setData(body)
      setError('')
    } catch (err) {
      setError(err.message || 'Unable to load attendance')
    } finally {
      setLoading(false)
    }
  }, [date, deviceId])

  useEffect(() => {
    load()
    if (!autoRefresh) return undefined
    const timer = setInterval(load, 30000)
    return () => clearInterval(timer)
  }, [load, autoRefresh])

  const summary = data?.summary
  const term = search.trim().toLowerCase()
  const matches = row => !term
    || row.employee_pin.toLowerCase().includes(term)
    || (row.name || '').toLowerCase().includes(term)
    || (row.employee_code || '').toLowerCase().includes(term)

  const present = (data?.present || []).filter(matches)
  const rows = {
    present,
    late: present.filter(row => row.late),
    absent: (data?.absent || []).filter(matches),
  }[view]

  const exportHref = format => `/api/reports/daily/export/?start=${date}&end=${date}&include_absent=1&format=${format}${deviceId !== 'all' ? `&device_id=${deviceId}` : ''}`

  return (
    <>
      <section className="welcome">
        <div>
          <h2>{data?.is_today === false ? `Attendance on ${date}` : 'Today’s Attendance'}</h2>
          <p>
            Who has punched in, who is late and who has not come in yet.
            {data && ` Late means the first punch is after ${data.late_after}.`}
          </p>
        </div>
        <span className="standalone">
          {autoRefresh ? 'LIVE · REFRESHES EVERY 30 S' : 'AUTO-REFRESH OFF'}
        </span>
      </section>

      <div className="device-toolbar report-toolbar">
        <label>
          Date
          <input type="date" value={date} max={todayISO()} onChange={e => setDate(e.target.value || todayISO())} />
        </label>
        <select value={deviceId} onChange={e => setDeviceId(e.target.value)}>
          <option value="all">All devices</option>
          {devices.map(device => <option key={device.id} value={device.id}>{device.name}</option>)}
        </select>
        <input type="search" placeholder="Search name, PIN or employee code" value={search} onChange={e => setSearch(e.target.value)} />
        <label className="checkbox">
          <input type="checkbox" checked={autoRefresh} onChange={e => setAutoRefresh(e.target.checked)} />
          Auto-refresh
        </label>
      </div>

      <div className="report-actions">
        <div className="quick-ranges">
          <button className="refresh-button" onClick={() => setDate(todayISO())}>Today</button>
          <button className="refresh-button" onClick={load} disabled={loading}>{loading ? 'Loading...' : '↻ Refresh'}</button>
        </div>
        <div className="quick-ranges">
          {data && <span className="page-note">Updated {new Date(data.generated_at).toLocaleTimeString('en-IN')}</span>}
          <a className="refresh-button export-button" href={exportHref('csv')}>⇩ CSV</a>
          <a className="refresh-button export-button" href={exportHref('xlsx')}>⇩ Excel</a>
        </div>
      </div>

      {error && <div className="api-error">Attendance error: {error}</div>}

      <section className="stats-grid attendance-stats">
        <div className="stat-card">
          <span className="stat-icon purple">◷</span>
          <div className="stat-label">Punches</div>
          <div className="stat-value">{summary?.total_punches ?? '—'}</div>
          <div className="stat-note">All devices{deviceId !== 'all' ? ' (filtered)' : ''}</div>
        </div>
        <button className={`stat-card stat-button ${view === 'present' ? 'selected' : ''}`} onClick={() => setView('present')}>
          <span className="stat-icon green">●</span>
          <div className="stat-label">Present</div>
          <div className="stat-value online-number">{summary?.present ?? '—'}</div>
          <div className="stat-note">{summary ? `${summary.on_time} on time · ${summary.single_punch} single punch` : ''}</div>
        </button>
        <button className={`stat-card stat-button ${view === 'late' ? 'selected' : ''}`} onClick={() => setView('late')}>
          <span className="stat-icon orange">!</span>
          <div className="stat-label">Late</div>
          <div className="stat-value late-number">{summary?.late ?? '—'}</div>
          <div className="stat-note">{data ? `First punch after ${data.late_after}` : ''}</div>
        </button>
        <button className={`stat-card stat-button ${view === 'absent' ? 'selected' : ''}`} onClick={() => setView('absent')}>
          <span className="stat-icon blue">○</span>
          <div className="stat-label">Not punched yet</div>
          <div className="stat-value offline-number">{summary?.absent ?? '—'}</div>
          <div className="stat-note">Registered device users</div>
        </button>
      </section>

      <div className="attendance-layout">
        <section className="section">
          <div className="section-heading">
            <div>
              <h2>{{ present: 'Present', late: 'Late arrivals', absent: 'Not punched yet' }[view]}</h2>
              <p>{rows.length} people{term ? ' match your search' : ''}</p>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                {view === 'absent' ? (
                  <tr><th>PIN</th><th>NAME</th><th>EMPLOYEE CODE</th></tr>
                ) : (
                  <tr><th>NAME</th><th>PIN</th><th>FIRST IN</th><th>LAST PUNCH</th><th>PUNCHES</th><th>HOURS</th><th>STATUS</th></tr>
                )}
              </thead>
              <tbody>
                {loading && !data && <tr><td colSpan="8">Loading attendance...</td></tr>}
                {data && rows.length === 0 && (
                  <tr><td colSpan="8">{view === 'absent' ? 'Everyone has punched.' : 'Nobody here yet.'}</td></tr>
                )}
                {view === 'absent' ? rows.map(row => (
                  <tr key={row.employee_pin}>
                    <td><strong>{row.employee_pin}</strong></td>
                    <td>{row.name || '—'}</td>
                    <td>{row.employee_code || '—'}</td>
                  </tr>
                )) : rows.map(row => (
                  <tr key={row.employee_pin}>
                    <td><strong>{row.name || row.employee_pin}</strong><div className="sub-text">{[row.employee_code, row.devices].filter(Boolean).join(' · ')}</div></td>
                    <td>{row.employee_pin}</td>
                    <td>{row.first_punch}</td>
                    <td>{row.punch_count > 1 ? row.last_punch : '—'}</td>
                    <td>{row.punch_count}</td>
                    <td>{row.worked || '—'}</td>
                    <td>
                      {row.late
                        ? <span className="attendance-status single">{formatLate(row.late_minutes)}</span>
                        : <span className="attendance-status present">On time</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section">
          <div className="section-heading">
            <div>
              <h2>Latest punches</h2>
              <p>Newest first</p>
            </div>
          </div>
          <div className="punch-feed">
            {(data?.recent_punches || []).length === 0 && <p className="page-note">No punches yet.</p>}
            {(data?.recent_punches || []).map(punch => (
              <div className="feed-item" key={punch.id}>
                <strong>{punch.time.slice(0, 5)}</strong>
                <div>
                  <div>{punch.name || punch.employee_pin}</div>
                  <small>{punch.employee_pin} · {punch.device_name} · {punch.verify || '—'}</small>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>

      <p className="page-note">
        Present means at least one punch on this date. "Not punched yet" lists registered device users with no
        punch, which can include security staff or people on leave. Change the late time with ATTENDANCE_WORK_START
        and ATTENDANCE_LATE_GRACE_MINUTES in .env.
      </p>
    </>
  )
}

export default AttendancePage
