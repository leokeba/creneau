# Créneau

Créneau is a lightweight shared-space booking app. The interface is in French; the source code and project documentation are in English.

## Features

- Shared day, week, month, and agenda views, with space filters.
- Click an empty week slot or month date to start a prefilled booking request.
- Member accounts and booking requests; the first registered account is the administrator.
- Invitation-only signup after setup, using one-time links that expire after seven days.
- Admin member management with account deactivation and reactivation; reservation history is preserved.
- Workspace email for invitations, new booking requests, decisions, and cancellations.
- Health/readiness endpoints, persistent auth-attempt throttling, and online SQLite backups.
- Administrator approval and rejection, with overlap indicators and explicit override.
- Multi-day bookings and weekly, biweekly, or custom-weekday recurrence.
- Recurrence pattern editing for the remaining occurrences or the whole series.
- Individual recurrence occurrences with one, following, or whole-series move scopes.
- Exception tracking so manually moved or cancelled occurrences are preserved by later series changes.
- SQLite persistence and responsive mobile agenda.

## Run locally

Requirements: Node.js 22+ and [uv](https://docs.astral.sh/uv/).

Start the API:

```sh
uv sync
uv run uvicorn main:app --reload
```

In another terminal, start the frontend:

```sh
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite. The development server proxies `/api` requests to the FastAPI server. The first account created becomes the administrator. After that, an administrator creates and shares invitation links from the Administration page.

The database is stored at `data/creneau.sqlite3` by default. Set `CRENEAU_DB_PATH` to change it. For HTTPS deployments, set `CRENEAU_COOKIE_SECURE=true` so session cookies are marked secure.

## Google Workspace email

Créneau sends mail through Google Workspace SMTP relay using STARTTLS on port 587. Configure the Workspace SMTP relay service to allow the production server's static outbound IP, or configure SMTP AUTH. Google recommends SMTP relay for application-generated messages; see the [Workspace SMTP relay guide](https://knowledge.workspace.google.com/admin/gmail/advanced/route-outgoing-smtp-relay-messages-through-google).

Set these variables in the deployment environment or secret manager:

```sh
CRENEAU_PUBLIC_URL=https://creneau.example.com
CRENEAU_EMAIL_FROM=reservations@example.com
CRENEAU_SMTP_HOST=smtp-relay.gmail.com
CRENEAU_SMTP_PORT=587
```

For SMTP AUTH, also set `CRENEAU_SMTP_USERNAME` and `CRENEAU_SMTP_PASSWORD` together. Leave both unset when the Workspace relay authenticates by IP. Never commit mail credentials. Invitation emails contain the same one-use, shareable link shown in the admin screen; they are not restricted to the recipient address. Booking actions still succeed if mail delivery fails, and the UI reports the notification failure.

## Backups and health checks

`GET /api/health` is a liveness check; `GET /api/ready` verifies the database is available. Create a consistent online backup with:

```sh
uv run python backup.py
```

By default, backups are written to the ignored `backups/` directory. Use `--output path/to/backup.sqlite3` to choose another path; existing files are never overwritten. To restore, stop the app, preserve a copy of the current database, then replace the configured database file with a verified backup before restarting.

Authentication allows five failed login attempts per IP/email pair, or five failed signups per IP, within 15 minutes.

## Validate

```sh
uv run pytest
cd frontend
npm run build
npm run lint
```
