# Deploying SUTRA

## Vercel

`index.py` starts the app with settings that suit Vercel, and `vercel.json` builds the site. The start file was tested with PostgreSQL on a laptop. It has not been published on Vercel yet.

1. Import the repository in Vercel.
2. Connect a PostgreSQL database (for example Neon in the Storage tab), so that `DATABASE_URL` is set. Without one, uploads and sign-ins can disappear at any time.
3. Add `SUTRA_ADMIN_PASSWORD`. For real data also add `SUTRA_DEMO_MODE=false` and a long random `SUTRA_HASH_KEY` before the first start. For a demo, add `SUTRA_DEMO_PASSWORD` for the sample users.
4. Deploy and sign in as `admin@sutra.local`.

Files can be up to 4 MB there. There are no background jobs: news is read when someone opens Project Radar.

## Docker Compose

```bash
cp .env.example .env
# edit .env: POSTGRES_PASSWORD, SUTRA_ADMIN_PASSWORD, and for real data SUTRA_DEMO_MODE=false
docker compose up -d --build
docker compose logs -f app
```

Open `http://<host>:8000` and sign in as `SUTRA_ADMIN_EMAIL`. If you left `SUTRA_ADMIN_PASSWORD` empty, read the generated one with:

```bash
docker compose exec app cat /app/data/initial-admin-password.txt
```

Schema migrations (Alembic) run automatically at startup. To run them by hand: `alembic upgrade head` with `DATABASE_URL` set.

## Production checklist

- `SUTRA_ENV=production`, `SUTRA_COOKIE_SECURE=true`, PostgreSQL `DATABASE_URL`. The app refuses to start otherwise.
- `SUTRA_DEMO_MODE=false`: no synthetic data, no demo users, demo reset disabled.
- `SUTRA_HASH_KEY`: a long random value, the same on every instance, kept with your other secrets.
- Terminate TLS in a reverse proxy (nginx, Caddy, a cloud load balancer) and forward to port 8000. Set `SUTRA_PUBLIC_URL` to the public https URL.
- Back up daily: `COMPOSE=1 scripts/backup.sh`, then copy `backups/` somewhere encrypted and off the host. Test `scripts/restore.sh` regularly.
- Review users and roles on the Users screen; remove anyone who has left.

## Without Docker

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=postgresql+psycopg://sutra:...@localhost:5432/sutra   # omit for SQLite (development)
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --proxy-headers
```

`./run.sh` and `run.bat` do the same for local development with SQLite.

## Scaling notes

- The app is stateless apart from the database, except two in-process pieces: the rate limiter and the background job thread. With several app processes, rate-limit at the proxy too, and set `SUTRA_BACKGROUND_JOBS=false` on all but one instance.
- The entity-resolution pipeline rebuilds the graph in memory after each change. A PostgreSQL advisory lock keeps rebuilds single-flight. This has been measured on the demo dataset (about 230 records). For tens of thousands of records, expect rebuilds of seconds, and measure before going live. Blocking keeps pair counts far below the naive n².
- Account lists, audit and import rows are paginated on the server. Indexes cover the lookup columns (GSTIN, source plus external id, import batch, account, review band, audit action, entity and time).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest backend/tests -q                                       # SQLite
TEST_DATABASE_URL=postgresql+psycopg://sutra:sutra@localhost/sutra_test python -m pytest backend/tests -q
```
