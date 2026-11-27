# Créneau

Créneau is a lightweight shared-space booking app. The interface is in French; the source code and project documentation are in English.

The server is split into a shared `core` (accounts, sessions, invitations, mail, migrations) and app modules, of which Créneau is the first. See [docs/architecture.md](docs/architecture.md) for the layout and for how sibling apps plug in.

## Features

- Shared day, week, month, and agenda views, with space filters.
- Click an empty week slot or month date to start a prefilled booking request.
- Member accounts and booking requests; the first registered account is the administrator.
- Invitation-only signup after setup, using one-time links that expire after seven days.
- Admin member management with account deactivation and reactivation; reservation history is preserved.
- Several administrators: admins promote and demote other accounts, and cannot change their own role, so the place always keeps one.
- Password reset by email (one-hour link), or with a 24-hour link an admin creates and hands over; a reset signs out every other device.
- "Mon compte": members change their display name and password.
- Workspace email for invitations, new booking requests, decisions, and cancellations.
- Health/readiness endpoints, persistent auth-attempt throttling, and online SQLite backups.
- Administrator approval and rejection, with overlap indicators and explicit override.
- Members withdraw their pending requests at any time and cancel their approved bookings until they start; admins are emailed when a confirmed slot frees up.
- Multi-day bookings and weekly, biweekly, or custom-weekday recurrence.
- Recurrence pattern editing for the remaining occurrences or the whole series.
- Individual recurrence occurrences with one, following, or whole-series move scopes.
- Exception tracking so manually moved or cancelled occurrences are preserved by later series changes.
- Recurring bookings keep their local time across daylight-saving changes; emails show local times.
- SQLite persistence with versioned per-module migrations, and a responsive mobile agenda.

## Run locally

Requirements: Node.js 22+ and [uv](https://docs.astral.sh/uv/).

Start the API:

```sh
uv sync
uv run uvicorn server.main:app --reload
```

In another terminal, start the frontend:

```sh
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite. The development server proxies `/api` requests to the FastAPI server at `http://127.0.0.1:8000`; set `CRENEAU_API_URL` to proxy elsewhere. The first account created becomes the administrator. After that, an administrator creates and shares invitation links from the Administration page.

The database is stored at `data/creneau.sqlite3` by default. Set `CRENEAU_DB_PATH` to change it. Pending schema migrations run at startup; existing databases are adopted in place. For HTTPS deployments, set `CRENEAU_COOKIE_SECURE=true` so session cookies are marked secure.

Set `CRENEAU_TIMEZONE` to the place's IANA time zone (default `Europe/Paris`). Invalid settings stop the server at startup rather than failing later.

## Google Workspace email

Créneau sends mail through Google Workspace SMTP relay using STARTTLS on port 587. Configure the Workspace SMTP relay service to allow the production server's static outbound IP, or configure SMTP AUTH. Google recommends SMTP relay for application-generated messages; see the [Workspace SMTP relay guide](https://knowledge.workspace.google.com/admin/gmail/advanced/route-outgoing-smtp-relay-messages-through-google).

Set these variables in the deployment environment or secret manager:

```sh
CRENEAU_PUBLIC_URL=https://creneau.example.com
CRENEAU_EMAIL_FROM=reservations@example.com
CRENEAU_SMTP_HOST=smtp-relay.gmail.com
CRENEAU_SMTP_PORT=587
```

For SMTP AUTH, also set `CRENEAU_SMTP_USERNAME` and `CRENEAU_SMTP_PASSWORD` together. Leave both unset when the Workspace relay authenticates by IP. Never commit mail credentials. Invitation emails contain the same one-use, shareable link shown in the admin screen; they are not restricted to the recipient address. Links in emails use `CRENEAU_PUBLIC_URL`, which must be HTTPS unless it points at the local network (`localhost`, a `.local` mDNS name, or a private IP). Password reset requests always answer the same way, so they do not reveal which addresses have accounts; delivery failures are only logged. Booking actions still succeed if mail delivery fails, and the UI reports the notification failure.

## Backups and health checks

`GET /api/health` is a liveness check; `GET /api/ready` verifies the database is available. Create a consistent online backup with:

```sh
uv run python -m server.backup
```

By default, backups are written to the ignored `backups/` directory. Use `--output path/to/backup.sqlite3` to choose another path; existing files are never overwritten. To restore, stop the app, preserve a copy of the current database, then replace the configured database file with a verified backup before restarting.

Authentication allows five failed login attempts per IP/email pair, or five failed signups per IP, within 15 minutes.

## Validate

```sh
uv run pytest
uv run ruff check server tests
uv run ruff format --check server tests
cd frontend
npm run lint
npm run build
```
