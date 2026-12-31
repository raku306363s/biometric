import { useEffect, useState } from 'react'

const todayISO = () => {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

export const deviceUse = device => (device.purpose === 'DOOR'
  ? `Door access only${device.door_only_from ? ` from ${device.door_only_from}` : ''}`
  : 'Attendance')

/** `device` is null (closed), {} (add an entrance terminal) or a device to edit. */
export default function DeviceSettings({ device, csrfToken, onClose, onSaved }) {
  const [form, setForm] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!device) return
    setForm({
      name: device.name || 'Main Entrance',
      ip_address: device.ip_address || '',
      port: device.port || 80,
      purpose: device.purpose || 'ATTENDANCE',
      door_only_from: device.door_only_from || todayISO(),
      serial_number: '',
    })
    setError('')
  }, [device])

  if (!device) return null

  const change = key => event => setForm({ ...form, [key]: event.target.value })

  const submit = async event => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/devices/save/', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
        body: JSON.stringify({ ...form, id: device.id }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`)
      onSaved()
      onClose()
    } catch (err) {
      setError(err.message || 'Unable to save the device')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal-card" onClick={e => e.stopPropagation()} onSubmit={submit}>
        <h2>{device.id ? 'Device settings' : 'Add entrance terminal'}</h2>
        {!device.id && (
          <p className="page-note">
            For the Hikvision DS-K1T320EFWX. You can add it before it is online; collection starts
            when it answers.
          </p>
        )}
        <label>Name<input value={form.name || ''} onChange={change('name')} maxLength="100" required /></label>
        <label>IP address<input value={form.ip_address || ''} onChange={change('ip_address')} placeholder="192.168.1.50" required /></label>
        <label>Port<input type="number" min="1" max="65535" value={form.port || ''} onChange={change('port')} required /></label>
        {!device.id && (
          <label>
            Serial number (optional, from the label)
            <input value={form.serial_number || ''} onChange={change('serial_number')} />
          </label>
        )}
        <label>
          Used for
          <select value={form.purpose} onChange={change('purpose')}>
            <option value="ATTENDANCE">Attendance</option>
            <option value="DOOR">Door access only</option>
          </select>
        </label>
        {form.purpose === 'DOOR' && (
          <label>
            Door access only from
            <input type="date" value={form.door_only_from} onChange={change('door_only_from')} required />
            <span>Punches before this date still count as attendance.</span>
          </label>
        )}
        {error && <p className="danger-text">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="refresh-button" onClick={onClose}>Cancel</button>
          <button type="submit" className="primary-button" disabled={busy}>{busy ? 'Saving...' : 'Save'}</button>
        </div>
      </form>
    </div>
  )
}
