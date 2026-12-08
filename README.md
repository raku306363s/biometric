# WiSilica Biometric

Attendance server for the eSSL X990 terminals. The devices push punches over
the ZKTeco "iclock" protocol to `http://192.168.1.33:85`, and staff use the
web console at `http://192.168.1.33:8080`.

| Part | Where |
| --- | --- |
| Django backend (`adms` app) | `backend/` |
| React console | `frontend/` |
| Services | `docker-compose.yml` (PostgreSQL 17, Redis, backend on 127.0.0.1:8000, console on :8080) |
| Device listener | host nginx on 192.168.1.33:85, only 192.168.1.224 and .221 allowed, proxies to the backend |

Console pages: Dashboard, Devices (status, firmware, counts, commands),
Device Users, Employee Mapping, and Reports (daily summary, punches, CSV /
Excel export). Logins use Django users in the `Administrator`, `HR` or
`Viewer` groups.

* Settings: copy `.env.example` to `.env`. Never commit `.env`.
* Deploying and testing: see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
* Tests: `cd backend && DJANGO_DB=sqlite DJANGO_SECRET_KEY=test python manage.py test adms`
