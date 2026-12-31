# Main entrance terminal (Hikvision DS-K1T320EFWX)

The main entrance terminal is the attendance device. The two eSSL X990s are
used for door access only (Finished Goods Store and Production Store).

The Hikvision terminal does not send punches the way the X990s do. The
`hikvision` service on the server connects to the terminal every 30 seconds
(ISAPI, HTTP port 80) and reads new punches. The terminal keeps up to 100,000
events, so punches made while the server or network is down are read later.
The first connection reads the last 30 days.

## 1. On the terminal, during installation

* Give it a **fixed IP address** that the server (192.168.1.33) can reach.
* Set the time zone to **India (UTC+5:30)** and turn on **NTP**.
* Create each person with **Employee ID = their existing device PIN** (for
  example `1011`, `WiINCDC174`). Then names, employee codes and old
  attendance stay linked to the same person. It holds at most 500 faces,
  1,000 cards and 1,000 fingerprints.
* Cards: the terminal reads **EM** cards.

## 2. Update the server

This works before the terminal is online. Run as root on 192.168.1.33:

```bash
cd /opt/wisilica-biometric
mkdir -p backups
docker compose exec -T db pg_dump -U biometric_admin -Fc biometric_db \
  > "backups/before-entrance-$(date +%Y%m%d-%H%M%S).dump"
git status --short          # should print nothing
git fetch origin
git checkout claude/project-thread-pyzguf
nano .env                   # add the two lines below
```

```
HIKVISION_USERNAME=admin
HIKVISION_PASSWORD=<the terminal's password>
```

If the password contains `$` or `#`, put it in single quotes. Do not paste it
in a chat.

```bash
docker compose build
docker compose run --rm backend python manage.py migrate
docker compose up -d
docker compose exec -T -e DJANGO_DB=sqlite backend python manage.py test adms
```

Migrations `0008` and `0009` only add columns and a table.

## 3. In the console (Administrator)

1. **Devices → + Add entrance terminal**: enter its IP address, use
   **Attendance**. It shows Offline until it answers.
2. Open each X990 → **Device settings**: give it its new name, choose **Door
   access only**, and enter the date it stopped being used for attendance.
   Punches before that date still count; later ones are listed under
   **Reports → Door access**.

The IP address in the settings of an X990 is only a note. If the X990s have
new addresses, also change the allowed addresses in the host nginx
configuration for port 85, or their door records will not arrive.

## 4. When the terminal is online

```bash
docker compose exec -T backend python manage.py poll_hikvision --once
```

It should print `OK`, with the number of new punches and users. Then punch once
at the entrance and look at **Attendance** within a minute.

| Message | What to do |
| --- | --- |
| Cannot reach the terminal | Check power, cable and IP address: `curl -I http://<terminal IP>` |
| Refused the user name or password | Correct `.env`, then `docker compose up -d`. The service waits 15 minutes between tries so that it does not lock the account |
| The terminal's clock is … behind / ahead | Correct the time zone and NTP on the terminal |
| Has serial number X, not Y | The IP address belongs to another device |

The same messages show on the **Devices** page. Service log:
`docker compose logs --since=30m hikvision`.

Users of this terminal are added and removed on the terminal or its web page.
The console copies the list about every 10 minutes.

## 5. Door log

**Door Log** in the console shows who was let in and what the entrance door
did. What arrives depends on the wiring:

| Event | Needs |
| --- | --- |
| Lock released / closed | Lock wired to the terminal's lock output |
| Exit button pressed | Button wired to the terminal's exit button input, not straight to the lock |
| Opened, closed, forced open, held open too long | A door sensor (magnetic contact) wired to the terminal's door contact input |

A magnetic lock is not a door sensor. Some have a sensor output (often
marked NO / NC / COM) that can be wired to the door contact input.

To test it, let one person in, open and close the door, hold it open longer
than the terminal's door-open time, and press the exit button. The events
should appear within a minute. If the card for Main Entrance still says "No
sensor data", the terminal is not reporting the sensor.

## 6. Test: do the X990s send door events?

The app does not read door events from the X990s yet, because it is not
known whether they send any. This test only looks; it changes nothing on
the server.

1. Wire a door sensor to **one** X990 and set the door sensor type (normally
   open or closed) in its access control menu.
2. Wait two minutes without using the door. Then write down the time and,
   one minute apart: open the door with a finger and close it; hold it open
   until the alarm; press the exit button; open it without a finger if that
   is possible.
3. Within 15 minutes, show everything the X990s sent apart from their
   regular check-ins:

   ```bash
   docker compose exec -T db psql -U biometric_admin -d biometric_db -c \
   "SELECT received_at AT TIME ZONE 'Asia/Kolkata' AS at, serial_number,
           path, query_string, left(raw_body, 300) AS body
    FROM adms_devicerequestlog
    WHERE serial_number LIKE 'OIN%' AND method = 'POST'
      AND received_at > now() - interval '15 minutes'
    ORDER BY id;"
   ```

Finger punches appear as `table=ATTLOG`. If other lines (for example
`OPLOG` in `table=OPERLOG`) appear at the times you opened or held the door,
the X990 reports door events and they can be added to the Door Log. If only
`ATTLOG` lines appear, it does not send them with its current settings. If
nothing appears, not even the punch, the device is not reaching the server.

## Rollback

```bash
docker compose stop hikvision && docker compose rm -f hikvision
git checkout claude/attendance-reports-and-handshake
docker compose build backend frontend && docker compose up -d
```

Migrations `0008` and `0009` can stay in place: the older code ignores them.
With the older code, store room door records count as attendance again.
