# Deploying and testing on 192.168.1.33

These steps update the running server at `/opt/wisilica-biometric` to this
branch, test the new device handshake on **Device 1 only**, and then turn it
on for Device 2. Run everything as root (or with `sudo`) on the server.

Attendance collection keeps working throughout: punches are stored for both
devices no matter which mode a device is in.

## What changes

| Area | Before | After |
| --- | --- | --- |
| Device registration (`GET /iclock/cdata?options=all`) | Plain `OK` | `GET OPTION FROM: <SN>` with stamps, poll delay and upload flags, for devices listed in `ADMS_FULL_PROTOCOL_SERIALS` |
| `getrequest` | Plain `OK` | Stores firmware and user / fingerprint / log counts from `INFO`. Sends queued commands (`C:<id>:<cmd>`) to listed devices |
| `devicecmd` | Logged only | Marks commands SUCCESS / FAILED |
| ATTLOG | Only exactly 9 tab fields | Any line with PIN and date-time, same duplicate key as before, so old punches are not duplicated |
| OPERLOG / USER records | Ignored | Device users saved (passwords never stored, redacted in the request log) |
| Web console | Dashboard, devices, users, mappings | Plus **Reports** (daily first/last punch, absent list, all punches, CSV and Excel download), device firmware and counts, command buttons for Administrators, "Present today" on the dashboard |
| Backend server | `runserver` (development) | `gunicorn`, 3 workers |
| Request log | Grows forever | `manage.py prune_request_logs` deletes rows older than 30 days |

The database change (migration `0005`) only adds columns and indexes. Old
code keeps working against it, so rolling back the code does not need a
database rollback.

## 1. Back up the database

```bash
cd /opt/wisilica-biometric
mkdir -p backups
docker compose exec -T db pg_dump -U biometric_admin -Fc biometric_db \
  > "backups/before-reports-$(date +%Y%m%d-%H%M%S).dump"
ls -lh backups/ | tail -3
```

## 2. Get the code

```bash
cd /opt/wisilica-biometric
git status --short          # should print nothing
git fetch origin
git checkout claude/attendance-reports-and-handshake
git log --oneline -3
```

(After the pull request is merged, use `git checkout main && git pull` instead.)

## 3. Check for old queued device commands

The new code delivers any PENDING row in `adms_devicecommand` to devices in
full-protocol mode. Look first:

```bash
docker compose exec -T db psql -U biometric_admin -d biometric_db -c \
"SELECT id, device_id, command, status, created_at
 FROM adms_devicecommand
 WHERE status IN ('PENDING','SENT')
 ORDER BY id;"
```

If anything is listed that you do **not** want sent to a device, cancel it:

```bash
docker compose exec -T db psql -U biometric_admin -d biometric_db -c \
"UPDATE adms_devicecommand SET status='FAILED', return_code='cancelled'
 WHERE status='PENDING';"
```

## 4. Turn the new protocol on for Device 1 only

```bash
cd /opt/wisilica-biometric
grep -q '^ADMS_FULL_PROTOCOL_SERIALS=' .env \
  && sed -i 's/^ADMS_FULL_PROTOCOL_SERIALS=.*/ADMS_FULL_PROTOCOL_SERIALS=OIN6110056102601613/' .env \
  || echo 'ADMS_FULL_PROTOCOL_SERIALS=OIN6110056102601613' >> .env
grep ADMS_ .env
```

## 5. Build, start and migrate

```bash
cd /opt/wisilica-biometric
docker compose build backend frontend
docker compose up -d backend frontend
docker compose exec -T backend python manage.py migrate
docker compose exec -T backend python manage.py check
docker compose ps
curl -s http://127.0.0.1:8000/health/; echo
```

`.env` is only read when a container is created, so after any later change
to `.env` use `docker compose up -d backend`, not `docker compose restart`.

Optional: run the automated tests inside the container (they use a
throw-away SQLite database, not PostgreSQL):

```bash
docker compose exec -T -e DJANGO_DB=sqlite backend python manage.py test adms
```

## 6. Test with Device 1

1. Check the handshake answer the device will get:

   ```bash
   curl -s "http://127.0.0.1:8000/iclock/cdata.aspx?SN=OIN6110056102601613&options=all"
   ```

   It should start with `GET OPTION FROM: OIN6110056102601613`. Device 2
   should still get `OK`:

   ```bash
   curl -s "http://127.0.0.1:8000/iclock/cdata.aspx?SN=OIN7050057051700938&options=all"; echo
   ```

2. Restart Device 1 (Menu → System → Restart, or power-cycle it) so it
   registers again, then watch for 2 to 3 minutes:

   ```bash
   docker compose logs -f --since=1m backend | grep -E 'OIN6110056102601613|ATTLOG|Error'
   ```

   You want to see `GET /iclock/cdata.aspx?SN=OIN6110056102601613&options=all`
   followed by regular `getrequest` polls about every 30 seconds.

3. Punch a finger on Device 1, wait up to a minute, then check:

   ```bash
   docker compose exec -T db psql -U biometric_admin -d biometric_db -c \
   "SELECT employee_pin, punch_time AT TIME ZONE 'Asia/Kolkata' AS local_time, device_id
    FROM adms_attendancepunch ORDER BY id DESC LIMIT 5;"
   ```

4. Open http://192.168.1.33:8080 → **Devices** → Device 1. Firmware and
   counts should appear within a minute. As an Administrator, press **INFO**;
   the command should go PENDING → SENT → SUCCESS within a minute or two.

5. Open **Reports**. Today's punches should show with first and last punch
   times. Try **CSV** and **Excel**.

6. Leave it running for at least 30 minutes (a working day is better) and
   confirm both devices keep uploading:

   ```bash
   docker compose exec -T db psql -U biometric_admin -d biometric_db -c \
   "SELECT d.name, d.last_seen AT TIME ZONE 'Asia/Kolkata' AS last_seen,
           d.last_attlog_at AT TIME ZONE 'Asia/Kolkata' AS last_upload,
           d.firmware_version, COUNT(a.id) AS punches,
           COUNT(*) - COUNT(DISTINCT a.transaction_key) AS duplicates
    FROM adms_biometricdevice d
    LEFT JOIN adms_attendancepunch a ON a.device_id = d.id
    GROUP BY d.id ORDER BY d.name;"
   ```

   `duplicates` must be 0.

### If Device 1 misbehaves

Put it back on the old replies straight away (punches keep being stored):

```bash
cd /opt/wisilica-biometric
sed -i 's/^ADMS_FULL_PROTOCOL_SERIALS=.*/ADMS_FULL_PROTOCOL_SERIALS=/' .env
docker compose up -d backend
```

Then send the output of `docker compose logs --since=30m backend`.

## 7. Turn it on for Device 2

```bash
cd /opt/wisilica-biometric
sed -i 's/^ADMS_FULL_PROTOCOL_SERIALS=.*/ADMS_FULL_PROTOCOL_SERIALS=*/' .env
docker compose up -d backend
```

Restart Device 2 and repeat the checks in step 6.

## 8. Clean up old request logs (daily)

Every poll is logged, about 6,000 rows a day for two devices. Check what
would be removed, then add a nightly job:

```bash
cd /opt/wisilica-biometric
docker compose exec -T backend python manage.py prune_request_logs --dry-run
( crontab -l 2>/dev/null; \
  echo '30 2 * * * cd /opt/wisilica-biometric && /usr/bin/docker compose exec -T backend python manage.py prune_request_logs >> /var/log/biometric-prune.log 2>&1' \
) | crontab -
crontab -l
```

Attendance punches are never deleted by this job.

## 9. Change the exposed passwords

The Django secret key and the PostgreSQL password appeared in a chat log, so
replace both.

**Django secret key** (this signs everyone out of the web console):

```bash
cd /opt/wisilica-biometric
NEW_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(50))")
sed -i "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=${NEW_KEY}|" .env
unset NEW_KEY
docker compose up -d backend
```

**PostgreSQL password.** `POSTGRES_PASSWORD` in `.env` is only used when the
database is first created, so change it inside PostgreSQL as well:

```bash
cd /opt/wisilica-biometric
docker compose exec db psql -U biometric_admin -d biometric_db
```

At the `biometric_db=#` prompt type `\password biometric_admin`, enter the
new password twice, then `\q`. Now put the same password in `.env` (edit the
`POSTGRES_PASSWORD=` line with `nano .env`) and recreate the backend:

```bash
docker compose up -d backend
curl -s http://127.0.0.1:8000/health/; echo
docker compose logs --since=2m backend | grep -i -E 'error|password' || echo "No errors"
```

## Full rollback

```bash
cd /opt/wisilica-biometric
git checkout main            # or the commit you were on before
docker compose build backend frontend
docker compose up -d backend frontend
```

Migration `0005` can stay in place. If you ever need to restore the backup
from step 1:

```bash
docker compose exec -T db pg_restore -U biometric_admin -d biometric_db --clean \
  < backups/before-reports-YYYYMMDD-HHMMSS.dump
```

## Attendance page and the late time

**Attendance** shows one day (today by default) and refreshes every 30
seconds: punches, present, late, not punched yet, and the latest punches.
Late means the first punch is after `ATTENDANCE_WORK_START` plus
`ATTENDANCE_LATE_GRACE_MINUTES` (default 09:30, no grace). To change it:

```bash
cd /opt/wisilica-biometric
echo 'ATTENDANCE_WORK_START=09:30' >> .env
echo 'ATTENDANCE_LATE_GRACE_MINUTES=10' >> .env
docker compose up -d backend
```

## Reference

* Report API (login required, any role):
  `GET /api/reports/daily/?start=YYYY-MM-DD&end=YYYY-MM-DD[&device_id=][&pin=][&include_absent=1]`,
  `GET /api/reports/punches/?start=&end=&page=&page_size=`, and the same
  paths with `/export/?format=csv|xlsx`.
* Commands (Administrator only): `POST /api/devices/<id>/commands/` with
  `{"command": "INFO" | "CHECK" | "DATA QUERY USERINFO"}`.
* Online means the device polled in the last 2 minutes (`ADMS_ONLINE_MINUTES`).
* All `ADMS_*` settings are listed in `.env.example`.

## Managing device users from the portal

Administrators can add, edit (name, privilege, card number, device
password) and delete users on the devices from **Device Users**. HR and
Viewer accounts only see the list and the change history.

* Only devices in `ADMS_FULL_PROTOCOL_SERIALS` accept changes.
* A change is queued and sent on the device's next check-in (about 30
  seconds). The **Device User Changes** table shows *Waiting for device* →
  *Sent* → *Done* or *Failed*. The user list only changes once the device
  answers *Done*. A change that has not been sent yet can be cancelled.
* Deleting asks you to type the PIN again. It removes the user and their
  fingerprints from the device; attendance already received is kept.
* Device passwords are sent to the device and then blanked out in the
  database (`Passwd=***`). They are never shown in the portal.
* Fingerprints and faces still have to be enrolled on the device itself.
* **Bulk delete:** tick users and press **Delete selected**. You must type
  `DELETE <number>` (for example `DELETE 5`) to confirm.
* **Changing a PIN:** edit the user and type the new PIN. The device cannot
  rename a PIN, so the portal (1) creates the user under the new PIN,
  (2) copies any fingerprints the server holds for the old PIN, and
  (3) deletes the old PIN, each step only after the previous one succeeded.
  If step 1 fails nothing changes. Once step 1 succeeds, past attendance and
  the employee code move to the new PIN.
* The server only holds fingerprints that were **enrolled after this update**
  (the device uploads new enrolments). For anyone enrolled earlier, the
  person must put their finger on the device again after a PIN change. In
  that case untick *Remove old PIN* so the old PIN keeps working until they
  re-enrol, then delete it.

### First test on Device 1

1. On Device 1, enrol a throw-away test user, e.g. PIN `9999`, name `Test`.
2. In the portal, **Device Users → Refresh**. If `9999` is not listed yet,
   open **Devices → Device 1** and press **CHECK**, wait a minute, refresh.
3. **Edit** `9999`, change the name to `Test Edit`, save. Within a minute
   the change should show **Done**, and the name on the device itself
   (Menu → User Mgt) should be `Test Edit`.
4. **Delete** `9999` (type the PIN to confirm). It should show **Done** and
   disappear from the device.

If step 3 shows **Failed**, the firmware wants the newer command format.
Switch and try again:

```bash
cd /opt/wisilica-biometric
echo 'ADMS_USER_COMMAND_STYLE=new' >> .env
docker compose up -d backend
```

To see exactly what the device answered:

```bash
docker compose exec -T db psql -U biometric_admin -d biometric_db -c \
"SELECT id, command, status, return_code, sent_at, completed_at
 FROM adms_devicecommand ORDER BY id DESC LIMIT 10;"
```
