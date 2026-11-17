# Créneau

Créneau is a lightweight shared-space booking app. The interface is in French; the source code and project documentation are in English.

## Features

- Shared day, week, month, and agenda views, with space filters.
- Click an empty week slot or month date to start a prefilled booking request.
- Member accounts and booking requests; the first registered account is the administrator.
- Invitation-only signup after setup, using one-time links that expire after seven days.
- Admin member management with account deactivation and reactivation; reservation history is preserved.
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

## Validate

```sh
uv run pytest
cd frontend
npm run build
npm run lint
```
