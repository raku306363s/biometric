# WiSilica Biometric

Attendance server. Punches come from the Hikvision DS-K1T320EFWX at the main
entrance, which the server reads over ISAPI. Two eSSL X990 terminals control
store room doors and push their records over the ZKTeco "iclock" protocol to
`http://192.168.1.33:85`. Staff use the web console at
`http://192.168.1.33:8080`.

| Part | Where |
| --- | --- |
| Django backend (`adms` app) | `backend/` |
| React console | `frontend/` |
| Services | `docker-compose.yml` (PostgreSQL 17, Redis, backend on 127.0.0.1:8000, console on :8080) |
| Entrance terminal reader | `hikvision` service (`manage.py poll_hikvision`) |
| Device listener | host nginx on 192.168.1.33:85, only 192.168.1.224 and .221 allowed, proxies to the backend |

Console pages: Dashboard, Devices (status, firmware, counts, commands),
Device Users, Employee Mapping, and Reports (daily summary, punches, CSV /
Excel export). Logins use Django users in the `Administrator`, `HR` or
`Viewer` groups.

* Settings: copy `.env.example` to `.env`. Never commit `.env`.
* Deploying and testing: see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
* Entrance terminal setup: see [docs/ENTRANCE_TERMINAL.md](docs/ENTRANCE_TERMINAL.md).
* Tests: `cd backend && DJANGO_DB=sqlite DJANGO_SECRET_KEY=test python manage.py test adms`
