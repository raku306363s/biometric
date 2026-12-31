import { useCallback, useEffect, useState } from 'react'
import './App.css'
import DoorLogPage from './DoorLogPage'
import ReportsPage from './ReportsPage'
import AttendancePage from './AttendancePage'
import DeviceSettings, { deviceUse } from './DeviceSettings'
import EmployeeCodesEditor from './EmployeeCodesEditor'
import { DeviceUserChanges, DeviceUserForm, privilegeLabel } from './DeviceUserAdmin'

function App() {
  const [page, setPage] = useState('dashboard')
  const [dashboard, setDashboard] = useState(null)
  const [deviceData, setDeviceData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [deviceLoading, setDeviceLoading] = useState(false)
  const [error, setError] = useState('')
  const [deviceError, setDeviceError] = useState('')
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [selectedDeviceId, setSelectedDeviceId] = useState(null)
  const [detailData, setDetailData] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [commandBusy, setCommandBusy] = useState(false)
  const [commandMessage, setCommandMessage] = useState('')
  const [userAction, setUserAction] = useState(null)
  const [changesKey, setChangesKey] = useState(0)
  const [selectedUsers, setSelectedUsers] = useState({})
  const [syncMessage, setSyncMessage] = useState('')
  const [deviceForm, setDeviceForm] = useState(null)

  const [deviceUsers, setDeviceUsers] = useState([])
  const [usersLoading, setUsersLoading] = useState(false)
  const [usersError, setUsersError] = useState('')
  const [usersSearch, setUsersSearch] = useState('')
  const [usersDeviceFilter, setUsersDeviceFilter] = useState('all')

  const [employeeMappings, setEmployeeMappings] = useState([])
  const [mappingsLoading, setMappingsLoading] = useState(false)
  const [mappingsError, setMappingsError] = useState('')
  const [mappingsDeviceFilter, setMappingsDeviceFilter] = useState('all')
  const [mappingsStatusFilter, setMappingsStatusFilter] = useState('all')

  const [authChecked, setAuthChecked] = useState(false)
  const [user, setUser] = useState(null)
  const [csrfToken, setCsrfToken] = useState('')
  const [loginUsername, setLoginUsername] = useState('')
  const [loginPassword, setLoginPassword] = useState('')
  const [loginError, setLoginError] = useState('')
  const [authBusy, setAuthBusy] = useState(false)

  useEffect(() => {
    const checkSession = async () => {
      try {
        const csrfResponse = await fetch('/api/auth/csrf/', {
          credentials: 'same-origin',
          cache: 'no-store',
        })

        if (!csrfResponse.ok) {
          throw new Error('Unable to initialise security token')
        }

        const csrfData = await csrfResponse.json()
        setCsrfToken(csrfData.csrfToken || '')

        const sessionResponse = await fetch('/api/auth/session/', {
          credentials: 'same-origin',
          cache: 'no-store',
        })

        if (sessionResponse.ok) {
          setUser(await sessionResponse.json())
        } else if (sessionResponse.status === 401) {
          setUser(null)
        } else {
          throw new Error(
            `Session check failed: HTTP ${sessionResponse.status}`
          )
        }
      } catch (err) {
        setLoginError(err.message || 'Unable to check login session')
      } finally {
        setAuthChecked(true)
      }
    }

    checkSession()
  }, [])

  const handleLogin = async event => {
    event.preventDefault()
    setAuthBusy(true)
    setLoginError('')

    try {
      const response = await fetch('/api/auth/login/', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken,
        },
        body: JSON.stringify({
          username: loginUsername,
          password: loginPassword,
        }),
      })

      const data = await response.json()

      if (!response.ok) {
        throw new Error(
          data.error || 'Login failed. Check your username and password.'
        )
      }

      setUser(data)
      if (data.csrfToken) setCsrfToken(data.csrfToken)
      setLoginPassword('')
      setLoginError('')
    } catch (err) {
      setLoginError(err.message || 'Unable to log in')
    } finally {
      setAuthBusy(false)
    }
  }

  const handleLogout = async () => {
    setAuthBusy(true)

    try {
      const response = await fetch('/api/auth/logout/', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'X-CSRFToken': csrfToken,
        },
      })

      if (!response.ok) throw new Error('Logout failed')

      setUser(null)
      setDashboard(null)
      setDeviceData(null)
      setDetailData(null)
      setPage('dashboard')
      setLoginPassword('')
      setLoginError('')
    } catch (err) {
      setLoginError(err.message || 'Unable to log out')
    } finally {
      setAuthBusy(false)
    }
  }

  const loadDashboard = useCallback(async () => {
    try {
      const response = await fetch('/api/dashboard/', { cache: 'no-store' })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      setDashboard(await response.json())
      setError('')
    } catch (err) {
      setError(err.message || 'Unable to load dashboard')
    } finally {
      setLoading(false)
    }
  }, [])

  const loadDevices = useCallback(async () => {
    setDeviceLoading(true)
    try {
      const response = await fetch('/api/devices/', { cache: 'no-store' })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      setDeviceData(await response.json())
      setDeviceError('')
    } catch (err) {
      setDeviceError(err.message || 'Unable to load devices')
    } finally {
      setDeviceLoading(false)
    }
  }, [])

  const loadDeviceDetail = useCallback(async (deviceId) => {
    if (!deviceId) return
    setDetailLoading(true)
    try {
      const response = await fetch(`/api/devices/${deviceId}/`, { cache: 'no-store' })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      setDetailData(await response.json())
      setDetailError('')
    } catch (err) {
      setDetailError(err.message || 'Unable to load device details')
    } finally {
      setDetailLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!user) return
    loadDashboard()
    const timer = setInterval(loadDashboard, 30000)
    return () => clearInterval(timer)
  }, [loadDashboard, user])

  useEffect(() => {
    if (!user || page !== 'devices') return
    loadDevices()
    const timer = setInterval(loadDevices, 30000)
    return () => clearInterval(timer)
  }, [page, loadDevices, user])

  useEffect(() => {
    if (!user || page !== 'device-detail' || !selectedDeviceId) return
    loadDeviceDetail(selectedDeviceId)
  }, [page, selectedDeviceId, loadDeviceDetail, user])

  const loadDeviceUsers = useCallback(async () => {
    setUsersLoading(true)
    try {
      const params = new URLSearchParams()
      if (usersDeviceFilter !== 'all') params.set('device_id', usersDeviceFilter)
      if (usersSearch.trim()) params.set('search', usersSearch.trim())

      const response = await fetch(`/api/device-users/?${params.toString()}`, {
        cache: 'no-store',
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      const data = await response.json()
      setDeviceUsers(data.device_users || [])
      setUsersError('')
    } catch (err) {
      setUsersError(err.message || 'Unable to load device users')
    } finally {
      setUsersLoading(false)
    }
  }, [usersDeviceFilter, usersSearch])

  const loadEmployeeMappings = useCallback(async () => {
    setMappingsLoading(true)
    try {
      const params = new URLSearchParams()
      if (mappingsDeviceFilter !== 'all') params.set('device_id', mappingsDeviceFilter)
      if (mappingsStatusFilter !== 'all') params.set('status', mappingsStatusFilter)

      const response = await fetch(`/api/employee-mappings/?${params.toString()}`, {
        cache: 'no-store',
      })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      const data = await response.json()
      setEmployeeMappings(data.mappings || [])
      setMappingsError('')
    } catch (err) {
      setMappingsError(err.message || 'Unable to load employee mappings')
    } finally {
      setMappingsLoading(false)
    }
  }, [mappingsDeviceFilter, mappingsStatusFilter])

  useEffect(() => {
    if (!user || page !== 'device-users') return
    loadDeviceUsers()
  }, [page, user, loadDeviceUsers])

  useEffect(() => {
    if (!user || page !== 'employee-mappings') return
    loadEmployeeMappings()
  }, [page, user, loadEmployeeMappings])

  const syncUsersFromDevices = async () => {
    setSyncMessage('')
    try {
      const response = await fetch('/api/device-users/sync/', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'X-CSRFToken': csrfToken },
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`)
      const parts = []
      if (data.queued.length) parts.push(`Asked ${data.queued.join(', ')} for their user lists. New users appear here within a minute or two; press Refresh.`)
      if (data.not_enabled.length) parts.push(`${data.not_enabled.join(', ')} not enabled for commands yet.`)
      if (data.automatic?.length) parts.push(`${data.automatic.join(', ')} updates by itself about every 10 minutes.`)
      setSyncMessage(parts.join(' '))
    } catch (err) {
      setSyncMessage(err.message || 'Unable to request a sync')
    }
  }

  const queueCommand = async (deviceId, command) => {
    setCommandBusy(true)
    setCommandMessage('')
    try {
      const response = await fetch(`/api/devices/${deviceId}/commands/`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken,
        },
        body: JSON.stringify({ command }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`)
      setCommandMessage(`${command} queued. It will be sent on the next device poll.`)
      loadDeviceDetail(deviceId)
    } catch (err) {
      setCommandMessage(err.message || 'Unable to queue command')
    } finally {
      setCommandBusy(false)
    }
  }

  const stats = dashboard?.statistics
  const devices = dashboard?.devices || []
  const punches = dashboard?.recent_attendance || []

  const filteredDevices = (deviceData?.devices || []).filter(device => {
    const term = search.toLowerCase()
    const matchesSearch =
      device.name.toLowerCase().includes(term) ||
      device.serial_number.toLowerCase().includes(term) ||
      device.ip_address.includes(term)

    const matchesStatus =
      statusFilter === 'all' ||
      (statusFilter === 'online' && device.is_online) ||
      (statusFilter === 'offline' && !device.is_online)

    return matchesSearch && matchesStatus
  })

  const formatDate = value => {
    if (!value) return 'Never connected'
    return new Date(value).toLocaleString('en-IN', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    })
  }

  const navigate = nextPage => {
    setPage(nextPage)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  if (!authChecked) {
    return (
      <div className="auth-screen">
        <div className="auth-card">
          <h1>WiSilica Biometric</h1>
          <p>Checking your secure session...</p>
        </div>
      </div>
    )
  }

  if (!user) {
    return (
      <div className="auth-screen">
        <form className="auth-card" onSubmit={handleLogin}>
          <div className="auth-brand">W</div>
          <h1>WiSilica Biometric</h1>
          <p>Sign in to the management console</p>

          {loginError && (
            <div className="auth-error">{loginError}</div>
          )}

          <label htmlFor="login-username">Username</label>
          <input
            id="login-username"
            type="text"
            autoComplete="username"
            value={loginUsername}
            onChange={event => setLoginUsername(event.target.value)}
            required
          />

          <label htmlFor="login-password">Password</label>
          <input
            id="login-password"
            type="password"
            autoComplete="current-password"
            value={loginPassword}
            onChange={event => setLoginPassword(event.target.value)}
            required
          />

          <button type="submit" disabled={authBusy || !csrfToken}>
            {authBusy ? 'Signing in...' : 'Sign In'}
          </button>

          <small>Authorised users only</small>
        </form>
      </div>
    )
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">W</div>
          <div>
            <strong>WiSilica</strong>
            <span>BIOMETRIC</span>
          </div>
        </div>

        <div className="menu-label">MAIN MENU</div>
        <nav>
          <button className={page === 'dashboard' ? 'active' : ''} onClick={() => navigate('dashboard')}>
            ▦ <span>Dashboard</span>
          </button>
          <button className={page === 'attendance' ? 'active' : ''} onClick={() => navigate('attendance')}>
            ◷ <span>Attendance</span>
          </button>
          <button className={page === 'devices' ? 'active' : ''} onClick={() => navigate('devices')}>
            ▣ <span>Devices</span>
          </button>
          {['Administrator', 'HR', 'Viewer'].includes(user.role) && (
            <>
              <button className={page === 'device-users' ? 'active' : ''} onClick={() => navigate('device-users')}>
                ♙ <span>Device Users</span>
              </button>
              <button className={page === 'employee-mappings' ? 'active' : ''} onClick={() => navigate('employee-mappings')}>
                ⇄ <span>Employee Mapping</span>
              </button>
            </>
          )}
          {['Administrator', 'HR', 'Viewer'].includes(user.role) && (
            <button className={page === 'door-log' ? 'active' : ''} onClick={() => navigate('door-log')}>
              ◫ <span>Door Log</span>
            </button>
          )}
          {['Administrator', 'HR', 'Viewer'].includes(user.role) && (
            <button className={page === 'reports' ? 'active' : ''} onClick={() => navigate('reports')}>
              ▤ <span>Reports</span>
            </button>
          )}
        </nav>

        <div className="sidebar-bottom">
          <div className="server-status"><span></span> Server running</div>
          <small>Standalone Management</small>
          <small>Version 1.0.0</small>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div>
            <div className="breadcrumb">
              Management / {{
                dashboard: 'Overview',
                devices: 'Devices',
                'device-detail': 'Devices / Device Details',
                'device-users': 'Device Users',
                'employee-mappings': 'Employee Mapping',
                reports: 'Attendance Reports',
                'door-log': 'Door Log',
                attendance: 'Attendance',
              }[page] || 'Overview'}
            </div>
            <h1>{{
              dashboard: 'Dashboard',
              devices: 'Device Management',
              'device-detail': 'Device Details',
              'device-users': 'Device Users',
              'employee-mappings': 'Employee Mapping',
              reports: 'Attendance Reports',
              'door-log': 'Door Log',
              attendance: 'Attendance',
            }[page] || 'Dashboard'}</h1>
          </div>
          <div className="profile">
            <div className="avatar">
              {(user.username || 'U').charAt(0).toUpperCase()}
            </div>
            <div>
              <strong>{user.username}</strong>
              <small>
                {{
                  Administrator: 'System Administrator',
                  HR: 'HR Manager',
                  Viewer: 'Read Only User',
                }[user.role] || 'Unassigned User'}
              </small>
            </div>
            <button
              type="button"
              className="logout-button"
              onClick={handleLogout}
              disabled={authBusy}
            >
              Logout
            </button>
          </div>
        </header>

        {page === 'dashboard' && (
          <>
            <section className="welcome">
              <div>
                <h2>Biometric Management</h2>
                <p>Monitor your devices and manage attendance from one place.</p>
              </div>
              <span className="standalone">STANDALONE SYSTEM</span>
            </section>

            {error && <div className="api-error">Dashboard API error: {error}</div>}

            <section className="stats-grid">
              <div className="stat-card">
                <span className="stat-icon blue">▣</span>
                <div className="stat-label">Registered Devices</div>
                <div className="stat-value">{loading ? '—' : stats?.registered_devices ?? 0}</div>
                <div className="stat-note">Registered terminals</div>
              </div>

              <div className="stat-card">
                <span className="stat-icon green">●</span>
                <div className="stat-label">Active Devices</div>
                <div className="stat-value">{loading ? '—' : stats?.active_devices ?? 0}</div>
                <div className="stat-note">
                  {loading ? 'Loading status...' : `${stats?.online_devices ?? 0} currently online`}
                </div>
              </div>

              <div className="stat-card">
                <span className="stat-icon purple">◷</span>
                <div className="stat-label">Attendance Records</div>
                <div className="stat-value">{loading ? '—' : stats?.attendance_records ?? 0}</div>
                <div className="stat-note">Records stored in database</div>
              </div>

              <div className="stat-card clickable-device" onClick={() => navigate('attendance')}>
                <span className="stat-icon orange">♙</span>
                <div className="stat-label">Present Today</div>
                <div className="stat-value">{loading ? '—' : stats?.present_today ?? 0}</div>
                <div className="stat-note">
                  {loading ? 'Loading...' : `${stats?.punches_today ?? 0} punches today · ${stats?.unique_employee_pins ?? 0} PINs seen overall`}
                </div>
              </div>
            </section>

            <section className="section" id="devices">
              <div className="section-heading">
                <div>
                  <h2>Biometric Devices</h2>
                  <p>Live status of registered attendance terminals</p>
                </div>
                <button className="text-link" onClick={() => navigate('devices')}>View all devices →</button>
              </div>

              <div className="device-grid">
                {loading && <p>Loading devices...</p>}
                {!loading && devices.map(device => (
                  <article
                    className="device-card clickable-device"
                    key={device.id}
                    onClick={() => {
                      setSelectedDeviceId(device.id)
                      setPage('device-detail')
                    }}
                  >
                    <div className="device-top">
                      <div className="device-icon">▣</div>
                      <span className={`status ${device.is_online ? 'connected' : 'registered'}`}>
                        <i></i>{device.is_online ? 'Online' : 'Offline'}
                      </span>
                    </div>
                    <h3>{device.name}</h3>
                    <p className="serial">{device.serial_number || 'Not connected yet'}</p>
                    <div className="device-detail"><span>IP Address</span><strong>{device.ip_address}</strong></div>
                    <div className="device-detail"><span>Port</span><strong>{device.port}</strong></div>
                    <div className="device-detail"><span>Last communication</span><strong>{formatDate(device.last_seen)}</strong></div>
                    <div className="device-detail"><span>Last attendance upload</span><strong>{formatDate(device.last_attlog_at)}</strong></div>
                    <div className="device-note">{deviceUse(device)}{device.is_active ? '' : ' · Deactivated'}</div>
                    {device.last_error && <div className="change-note">{device.last_error}</div>}
                    <button className="manage-link" onClick={() => navigate('devices')}>Manage device →</button>
                  </article>
                ))}
              </div>
            </section>

            <section className="section">
              <div className="section-heading">
                <div>
                  <h2>Recent Attendance</h2>
                  <p>Latest records received from biometric devices</p>
                </div>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>EMPLOYEE PIN</th><th>DEVICE</th><th>DATE</th><th>TIME</th><th>STATUS</th></tr>
                  </thead>
                  <tbody>
                    {loading && <tr><td colSpan="5">Loading attendance records...</td></tr>}
                    {!loading && punches.length === 0 && <tr><td colSpan="5">No attendance records found.</td></tr>}
                    {!loading && punches.map(punch => (
                      <tr key={punch.id}>
                        <td><strong>{punch.employee_pin}</strong></td>
                        <td>{punch.device_name}</td>
                        <td>{punch.date || '—'}</td>
                        <td>{punch.time || '—'}</td>
                        <td><span className="received">Received</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}

        {page === 'devices' && (
          <>
            <section className="welcome">
              <div>
                <h2>Biometric Device Management</h2>
                <p>View registered terminals and monitor device communication.</p>
              </div>
              <span className="standalone">{user.role === 'Administrator' ? 'EDITABLE' : 'READ ONLY'}</span>
            </section>

            <section className="stats-grid device-summary">
              <div className="stat-card">
                <div className="stat-label">Total Devices</div>
                <div className="stat-value">{deviceData?.count ?? '—'}</div>
              </div>
              <div className="stat-card">
                <div className="stat-label">Online</div>
                <div className="stat-value online-number">
                  {deviceData ? deviceData.devices.filter(d => d.is_online).length : '—'}
                </div>
              </div>
              <div className="stat-card">
                <div className="stat-label">Offline</div>
                <div className="stat-value offline-number">
                  {deviceData ? deviceData.devices.filter(d => !d.is_online).length : '—'}
                </div>
              </div>
              <div className="stat-card">
                <div className="stat-label">Recent communications</div>
                <div className="stat-value">{deviceData?.recent_communications?.length ?? '—'}</div>
              </div>
            </section>

            <section className="section">
              <div className="section-heading">
                <div>
                  <h2>Registered Devices</h2>
                  <p>Device details and current communication status</p>
                </div>
                <div className="quick-ranges">
                  {user.role === 'Administrator' && (
                    <button className="primary-button" onClick={() => setDeviceForm({})}>
                      + Add entrance terminal
                    </button>
                  )}
                  <button className="refresh-button" onClick={loadDevices} disabled={deviceLoading}>
                    {deviceLoading ? 'Refreshing...' : '↻ Refresh'}
                  </button>
                </div>
              </div>

              <div className="device-toolbar">
                <input
                  type="search"
                  placeholder="Search name, serial number or IP address"
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                />
                <select value={statusFilter} onChange={e => setStatusFilter(e.target.value)}>
                  <option value="all">All statuses</option>
                  <option value="online">Online</option>
                  <option value="offline">Offline</option>
                </select>
              </div>

              {deviceError && <div className="api-error">Device API error: {deviceError}</div>}
              {deviceLoading && !deviceData && <p>Loading devices...</p>}

              <div className="device-grid">
                {filteredDevices.map(device => (
                  <article
                    className="device-card clickable-device"
                    key={device.id}
                    onClick={() => {
                      setSelectedDeviceId(device.id)
                      setPage('device-detail')
                    }}
                  >
                    <div className="device-top">
                      <div className="device-icon">▣</div>
                      <span className={`status ${device.is_online ? 'connected' : 'registered'}`}>
                        <i></i>{device.is_online ? 'Online' : 'Offline'}
                      </span>
                    </div>
                    <h3>{device.name}</h3>
                    <p className="serial">Serial: {device.serial_number || 'read on first connection'}</p>
                    <div className="device-detail"><span>IP Address</span><strong>{device.ip_address}</strong></div>
                    <div className="device-detail"><span>Communication port</span><strong>{device.port}</strong></div>
                    <div className="device-detail"><span>Last communication</span><strong>{formatDate(device.last_seen)}</strong></div>
                    <div className="device-detail"><span>Last attendance upload</span><strong>{formatDate(device.last_attlog_at)}</strong></div>
                    <div className="device-detail"><span>Firmware</span><strong>{device.firmware_version || '—'}</strong></div>
                    <div className="device-detail"><span>Users / fingerprints / logs</span><strong>{device.user_count ?? '—'} / {device.fingerprint_count ?? '—'} / {device.attendance_count ?? '—'}</strong></div>
                    <div className="device-detail"><span>Registered on</span><strong>{formatDate(device.created_at)}</strong></div>
                    <div className="device-note">
                      {deviceUse(device)}
                      {' · '}
                      {device.is_active ? 'Active device' : 'Deactivated device'}
                      {device.protocol === 'ICLOCK' && (device.full_protocol ? ' · Full protocol enabled' : ' · Basic mode (no commands)')}
                    </div>
                    {device.last_error && <div className="change-note">{device.last_error}</div>}
                  </article>
                ))}
              </div>

              {!deviceLoading && deviceData && filteredDevices.length === 0 && (
                <div className="empty-state">No devices match your search or status filter.</div>
              )}
            </section>

            <section className="section">
              <div className="section-heading">
                <div>
                  <h2>Recent Communication History</h2>
                  <p>Latest requests received by the ADMS server</p>
                </div>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>DEVICE</th><th>SERIAL NUMBER</th><th>METHOD</th><th>ENDPOINT</th><th>RECEIVED</th></tr>
                  </thead>
                  <tbody>
                    {(deviceData?.recent_communications || []).map(log => (
                      <tr key={log.id}>
                        <td><strong>{log.device_name}</strong></td>
                        <td>{log.serial_number || '—'}</td>
                        <td>{log.method}</td>
                        <td>{log.path}</td>
                        <td>{formatDate(log.received_at)}</td>
                      </tr>
                    ))}
                    {deviceData && deviceData.recent_communications.length === 0 && (
                      <tr><td colSpan="5">No communication records found.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}

        {page === 'device-detail' && (
          <section className="section">
            <div className="detail-actions">
              <button className="refresh-button" onClick={() => navigate('devices')}>
                ← Back to Devices
              </button>
              {user.role === 'Administrator' && detailData && (
                <button className="refresh-button" onClick={() => setDeviceForm(detailData.device)}>
                  Device settings
                </button>
              )}
              <button
                className="refresh-button"
                onClick={() => loadDeviceDetail(selectedDeviceId)}
                disabled={detailLoading}
              >
                {detailLoading ? 'Refreshing...' : '↻ Refresh'}
              </button>
            </div>

            {detailLoading && !detailData && <p>Loading device details...</p>}
            {detailError && <div className="api-error">Device details error: {detailError}</div>}

            {detailData?.device.last_error && <div className="api-error">{detailData.device.last_error}</div>}

            {detailData && (
              <>
                <section className="welcome">
                  <div>
                    <h2>{detailData.device.name}</h2>
                    <p>Serial number: {detailData.device.serial_number || 'read on first connection'}</p>
                  </div>
                  <span className={`status ${detailData.device.is_online ? 'connected' : 'registered'}`}>
                    <i></i>{detailData.device.is_online ? 'Online' : 'Offline'}
                  </span>
                </section>

                <section className="stats-grid device-summary">
                  <div className="stat-card">
                    <div className="stat-label">IP Address</div>
                    <div className="detail-value">{detailData.device.ip_address}</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Communication Port</div>
                    <div className="detail-value">{detailData.device.port}</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Communication Records</div>
                    <div className="detail-value">{detailData.communication_count}</div>
                  </div>
                  <div className="stat-card">
                    <div className="stat-label">Device Status</div>
                    <div className="detail-value">{detailData.device.is_active ? 'Active' : 'Deactivated'}</div>
                  </div>
                </section>

                <section className="section">
                  <div className="section-heading">
                    <div>
                      <h2>Device Information</h2>
                      <p>Registration and latest communication details</p>
                    </div>
                  </div>
                  <div className="stat-card">
                    <div className="detail-row">
                      <span>Used for</span>
                      <strong>{deviceUse(detailData.device)}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Last communication</span>
                      <strong>{formatDate(detailData.device.last_seen)}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Registered on</span>
                      <strong>{formatDate(detailData.device.created_at)}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Last attendance upload</span>
                      <strong>{formatDate(detailData.device.last_attlog_at)}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Firmware (Push service)</span>
                      <strong>{detailData.device.firmware_version || 'Not reported yet'}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Users / fingerprints / attendance logs on device</span>
                      <strong>
                        {detailData.device.user_count ?? '—'} / {detailData.device.fingerprint_count ?? '—'} / {detailData.device.attendance_count ?? '—'}
                      </strong>
                    </div>
                    <div className="detail-row">
                      <span>Counts reported</span>
                      <strong>{formatDate(detailData.device.info_updated_at)}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Protocol mode</span>
                      <strong>{detailData.device.protocol === 'HIKVISION'
                        ? 'Hikvision ISAPI (read by the server)'
                        : detailData.device.full_protocol ? 'Full (options and commands)' : 'Basic (no commands)'}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Last registration handshake</span>
                      <strong>{formatDate(detailData.device.registered_at)}</strong>
                    </div>
                  </div>
                </section>

                {detailData.device.protocol === 'ICLOCK' && (<>
                <section className="section">
                  <div className="section-heading">
                    <div>
                      <h2>Device Commands</h2>
                      <p>Commands are delivered the next time the device polls the server</p>
                    </div>
                  </div>
                  {user.role === 'Administrator' && detailData.device.full_protocol && (
                    <div className="command-buttons">
                      {Object.entries(detailData.allowed_commands || {}).map(([command, description]) => (
                        <button
                          key={command}
                          className="refresh-button"
                          title={description}
                          disabled={commandBusy}
                          onClick={() => queueCommand(detailData.device.id, command)}
                        >
                          {command}
                        </button>
                      ))}
                    </div>
                  )}
                  {commandMessage && <p className="page-note">{commandMessage}</p>}
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr><th>COMMAND</th><th>STATUS</th><th>RETURN</th><th>QUEUED</th><th>SENT</th><th>COMPLETED</th></tr>
                      </thead>
                      <tbody>
                        {(detailData.commands || []).map(command => (
                          <tr key={command.id}>
                            <td><strong>{command.command}</strong></td>
                            <td>{command.status}</td>
                            <td>{command.return_code || '—'}</td>
                            <td>{formatDate(command.created_at)}</td>
                            <td>{command.sent_at ? formatDate(command.sent_at) : '—'}</td>
                            <td>{command.completed_at ? formatDate(command.completed_at) : '—'}</td>
                          </tr>
                        ))}
                        {(detailData.commands || []).length === 0 && (
                          <tr><td colSpan="6">No commands sent to this device.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="section">
                  <div className="section-heading">
                    <div>
                      <h2>Communication History</h2>
                      <p>Latest requests received from this device</p>
                    </div>
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr><th>METHOD</th><th>ENDPOINT</th><th>REMOTE IP</th><th>RECEIVED</th></tr>
                      </thead>
                      <tbody>
                        {detailData.communications.map(log => (
                          <tr key={log.id}>
                            <td>{log.method}</td>
                            <td>{log.path}</td>
                            <td>{log.remote_ip || '—'}</td>
                            <td>{formatDate(log.received_at)}</td>
                          </tr>
                        ))}
                        {detailData.communications.length === 0 && (
                          <tr><td colSpan="4">No communication records found.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>
                </>)}
              </>
            )}
          </section>
        )}

        {page === 'device-users' && (
          <>
            <section className="welcome">
              <div>
                <h2>Device Users</h2>
                <p>Users registered on Door 1 and Door 2 biometric terminals.</p>
              </div>
              <span className="standalone">{user.role === 'Administrator' ? 'ADMINISTRATOR' : 'READ ONLY'}</span>
            </section>

            <section className="section">
              <div className="section-heading">
                <div>
                  <h2>Registered Device Users</h2>
                  <p>{deviceUsers.length} records currently displayed</p>
                </div>
                <div className="quick-ranges">
                  {['Administrator', 'HR'].includes(user.role) && (
                    <button className="refresh-button" onClick={syncUsersFromDevices}>
                      ⇅ Sync from devices
                    </button>
                  )}
                  {user.role === 'Administrator' && (
                    <>
                      <button
                        className="danger-button"
                        disabled={Object.keys(selectedUsers).length === 0}
                        onClick={() => setUserAction({ mode: 'bulk-delete', users: Object.values(selectedUsers) })}
                      >
                        Delete selected ({Object.keys(selectedUsers).length})
                      </button>
                      <button className="primary-button" onClick={() => setUserAction({ mode: 'add' })}>
                        + Add user
                      </button>
                    </>
                  )}
                  <button className="refresh-button" onClick={loadDeviceUsers} disabled={usersLoading}>
                    {usersLoading ? 'Refreshing...' : '↻ Refresh'}
                  </button>
                </div>
              </div>

              <div className="device-toolbar">
                <input
                  type="search"
                  placeholder="Search PIN, name or card number"
                  value={usersSearch}
                  onChange={e => setUsersSearch(e.target.value)}
                />
                <select value={usersDeviceFilter} onChange={e => setUsersDeviceFilter(e.target.value)}>
                  <option value="all">All devices</option>
                  {devices.map(device => (
                    <option key={device.id} value={device.id}>{device.name}</option>
                  ))}
                </select>
              </div>

              {syncMessage && <div className="page-note mapping-message">{syncMessage}</div>}
              {usersError && <div className="api-error">Device Users API error: {usersError}</div>}

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {user.role === 'Administrator' && (
                        <th>
                          <input
                            type="checkbox"
                            aria-label="Select all"
                            checked={deviceUsers.some(item => item.can_edit) && deviceUsers.every(item => !item.can_edit || selectedUsers[item.id])}
                            onChange={e => {
                              const next = {}
                              if (e.target.checked) deviceUsers.filter(item => item.can_edit).forEach(item => { next[item.id] = item })
                              setSelectedUsers(next)
                            }}
                          />
                        </th>
                      )}
                      <th>DEVICE</th>
                      <th>PIN</th>
                      <th>NAME</th>
                      <th>CARD NUMBER</th>
                      <th>PRIVILEGE</th>
                      <th>LAST SEEN</th>
                      {user.role === 'Administrator' && <th></th>}
                    </tr>
                  </thead>
                  <tbody>
                    {usersLoading && deviceUsers.length === 0 && (
                      <tr><td colSpan="8">Loading device users...</td></tr>
                    )}
                    {!usersLoading && !usersError && deviceUsers.length === 0 && (
                      <tr><td colSpan="8">No device users found.</td></tr>
                    )}
                    {deviceUsers.map(item => (
                      <tr key={item.id}>
                        {user.role === 'Administrator' && (
                          <td>
                            <input
                              type="checkbox"
                              aria-label={`Select ${item.pin}`}
                              checked={!!selectedUsers[item.id]}
                              disabled={!item.can_edit}
                              onChange={e => {
                                const next = { ...selectedUsers }
                                if (e.target.checked) next[item.id] = item
                                else delete next[item.id]
                                setSelectedUsers(next)
                              }}
                            />
                          </td>
                        )}
                        <td><strong>{item.device_name}</strong></td>
                        <td>{item.pin}</td>
                        <td>{item.name || '—'}</td>
                        <td>{item.card_number || '—'}</td>
                        <td>{privilegeLabel(item.privilege)}</td>
                        <td>{formatDate(item.last_seen_on_device)}</td>
                        {user.role === 'Administrator' && (
                          <td className="row-actions">
                            {item.can_edit ? (
                              <>
                                <button className="refresh-button small-button" onClick={() => setUserAction({ mode: 'edit', user: item })}>Edit</button>
                                <button className="refresh-button small-button danger-outline" onClick={() => setUserAction({ mode: 'delete', user: item })}>Delete</button>
                              </>
                            ) : <span className="sub-text">Managed on the terminal</span>}
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="page-note">
                Maximum 500 records per request.
                {user.role === 'Administrator'
                  ? ' Edits and deletes are sent to the device on its next check-in; the list updates when the device confirms.'
                  : ' Only Administrators can change device users.'}
              </p>
            </section>

            <DeviceUserChanges
              csrfToken={csrfToken}
              isAdmin={user.role === 'Administrator'}
              refreshKey={changesKey}
              onApplied={loadDeviceUsers}
            />

            <DeviceUserForm
              action={userAction}
              devices={devices.filter(device => device.full_protocol)}
              csrfToken={csrfToken}
              onClose={() => setUserAction(null)}
              onQueued={() => { setChangesKey(key => key + 1); setSelectedUsers({}) }}
            />
          </>
        )}

        {page === 'employee-mappings' && (
          <>
            <section className="welcome">
              <div>
                <h2>Employee PIN Mapping</h2>
                <p>Link each device PIN to its employee code. Reports and exports use this code.</p>
              </div>
              <span className="standalone">
                {['Administrator', 'HR'].includes(user.role) ? 'EDITABLE' : 'READ ONLY'}
              </span>
            </section>

            <EmployeeCodesEditor
              devices={devices}
              csrfToken={csrfToken}
              canEdit={['Administrator', 'HR'].includes(user.role)}
              onChanged={loadEmployeeMappings}
            />

            <section className="section">
              <div className="section-heading">
                <div>
                  <h2>Employee Mappings</h2>
                  <p>{employeeMappings.length} mappings currently displayed</p>
                </div>
                <button className="refresh-button" onClick={loadEmployeeMappings} disabled={mappingsLoading}>
                  {mappingsLoading ? 'Refreshing...' : '↻ Refresh'}
                </button>
              </div>

              <div className="device-toolbar">
                <select value={mappingsDeviceFilter} onChange={e => setMappingsDeviceFilter(e.target.value)}>
                  <option value="all">All devices</option>
                  {devices.map(device => (
                    <option key={device.id} value={device.id}>{device.name}</option>
                  ))}
                </select>
                <select value={mappingsStatusFilter} onChange={e => setMappingsStatusFilter(e.target.value)}>
                  <option value="all">All mapping statuses</option>
                  <option value="PENDING">Pending</option>
                  <option value="VERIFIED">Verified</option>
                  <option value="REJECTED">Rejected</option>
                </select>
              </div>

              {mappingsError && <div className="api-error">Employee Mapping API error: {mappingsError}</div>}

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>EMPLOYEE CODE</th>
                      <th>DEVICE</th>
                      <th>DEVICE PIN</th>
                      <th>STATUS</th>
                      <th>VERIFIED AT</th>
                      <th>NOTES</th>
                    </tr>
                  </thead>
                  <tbody>
                    {mappingsLoading && employeeMappings.length === 0 && (
                      <tr><td colSpan="6">Loading employee mappings...</td></tr>
                    )}
                    {!mappingsLoading && !mappingsError && employeeMappings.length === 0 && (
                      <tr><td colSpan="6">No employee mappings found.</td></tr>
                    )}
                    {employeeMappings.map(mapping => (
                      <tr key={mapping.id}>
                        <td><strong>{mapping.employee_code}</strong></td>
                        <td>{mapping.device_name}</td>
                        <td>{mapping.device_pin}</td>
                        <td><span className={`mapping-status ${mapping.status.toLowerCase()}`}>{mapping.status}</span></td>
                        <td>{formatDate(mapping.verified_at)}</td>
                        <td>{mapping.notes || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="page-note">Every saved mapping. Change or remove a code in Set Employee Codes above.</p>
            </section>
          </>
        )}

        <DeviceSettings
          device={deviceForm}
          csrfToken={csrfToken}
          onClose={() => setDeviceForm(null)}
          onSaved={() => {
            loadDevices()
            loadDashboard()
            if (page === 'device-detail') loadDeviceDetail(selectedDeviceId)
          }}
        />

        {page === 'door-log' && <DoorLogPage devices={devices} />}
        {page === 'reports' && <ReportsPage devices={devices} />}
        {page === 'attendance' && <AttendancePage devices={devices} />}

        <footer>
          © 2026 WiSilica Biometric Management
          <span>Horilla integration: Not enabled</span>
        </footer>
      </main>
    </div>
  )
}

export default App
