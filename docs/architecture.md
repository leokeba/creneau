# Architecture

Créneau is the first app of what is meant to become a small suite of tools for one place: one
deployment, one set of accounts, several apps. The code is split along that line now, while there
is only one app, so that a sibling does not have to untangle Créneau first.

## Shape: a modular monolith

```text
server/
  core/                 shared by every app — never imports from server/apps
    config.py           Settings, read once from the environment
    db.py               connections, explicit transactions, time storage format
    migrations.py       versioned migrations, tracked per module
    errors.py           AppError hierarchy → one JSON error shape
    auth.py             Account, session cookie, CurrentUser/AdminUser dependencies, throttling
    accounts.py         /api/session, /api/auth/*, /api/invitations, /api/members, health
    mail.py             Mailer protocol, SMTP relay implementation, best-effort notifications
    schema.py           core tables: users, sessions, invitations, auth_failures
    modules.py          AppModule: the contract an app implements
  apps/creneau/         the booking app, under /api/creneau
    models.py           request/response shapes
    recurrence.py       pure date rules (local time, DST-safe)
    repository.py       SQL
    service.py          booking rules, one transaction per action
    notifications.py    booking emails
    router.py           thin HTTP layer
    schema.py           Créneau tables and their migrations
  main.py               create_app(): core + INSTALLED_APPS
  backup.py             python -m server.backup

frontend/src/
  core/                 session, sign-in screen, app shell, member admin, HTTP client
  apps/creneau/         Créneau pages, calendar, dialogs, API client
  App.tsx               <SessionGate><CreneauApp /></SessionGate>
```

One process and one SQLite database is the right size for a single place: shared accounts are a
foreign key, not a protocol, and a cross-app interaction is a function call inside a transaction.
The module boundary keeps the option of splitting later without paying for it now.

## Rules that keep the boundary honest

- **Dependencies point one way.** `apps/*` import from `core`; `core` never imports an app. One
  app does not import another app's internals (see "Cross-app interactions").
- **Each module owns its tables and migrations.** `schema_migrations` records `(module, version)`,
  so apps evolve independently. Name new tables with the app's prefix (`events_…`); Créneau's
  tables predate this rule and keep their names.
- **Each app's API lives under `/api/<name>/`.** Core routes stay at `/api/…`.
- **Identity comes from core only.** Endpoints declare `user: CurrentUser` or `admin: AdminUser`
  and receive an `Account`; nothing else reads the session cookie or the `users` table's secrets.
- **Errors are `AppError`s.** Services raise `Invalid`, `Forbidden`, `Conflict`…; the HTTP layer
  turns them into `{"detail": …}`. The frontend's `ApiError` reads that single shape.
- **Mail goes through the `Mailer` protocol**, injected by `create_app`, so tests record it.
- **Times are stored in UTC and reasoned about in the place's time zone** (`CRENEAU_TIMEZONE`).

## Adding a sibling app

1. Create `server/apps/<name>/` with `router.py` (`APIRouter(prefix="/api/<name>")`),
   `schema.py` (`MIGRATIONS`), and `__init__.py` exposing `module = AppModule(...)`.
2. Append it to `INSTALLED_APPS` in `server/main.py`.
3. Add `frontend/src/apps/<name>/` with its pages, rendered inside the shared `AppShell`.
4. When there are two apps, give the shell an app switcher (the "Le lieu" card in the sidebar
   is the natural place) and move the page state into the URL (`/<app>/<page>`), so emails and
   other apps can link to a precise screen. The production server then needs an SPA fallback.

## What sibling apps will likely need next

None of these exist yet, deliberately; each has an obvious place to go when a second app
creates a real need.

- **Per-app roles.** Today `users.role` is a place-wide admin/member flag. If someone should
  manage one app but not another, add a core `app_roles (user_id, app, role)` table and an
  `require_role(app, role)` dependency next to `AdminUser`, instead of adding roles to `users`.
- **Shared places.** Spaces (rooms) are Créneau's today. If a second app needs to refer to the
  same rooms (events, maintenance…), move `spaces` to core rather than duplicating it.
- **Cross-app interactions.** For "app B reacts to something in app A" (an event published when
  a booking is approved, a shared activity feed), prefer an in-process domain event dispatched
  after commit, with handlers registered by each module, over one app calling another's
  service. If delivery must survive a crash, write events to an outbox table in the same
  transaction and dispatch from there.
- **Notifications.** Emails are sent synchronously after commit, best-effort. With more apps,
  move delivery to that outbox and a background worker, and give users per-app notification
  preferences in core.
- **Shared frontend package.** If a sibling becomes a separate frontend, extract `src/core` into
  a workspace package; it already has no dependency on Créneau.
