# Crowdsourced City Issue Reporter (Civic Valley) – Backend

Backend REST API for the Crowdsourced City Issue Reporter capstone project. Residents of the Kathmandu Valley (Kathmandu, Lalitpur and Bhaktapur) report civic issues. Municipality Staff, District Admins and a Superadmin assign, track and resolve them.

The full requirements and their implementation status are kept in the project's requirements baseline document.

## Tech Stack

- Python 3.14
- Django 6.1
- Django REST Framework
- Simple JWT (tokens stored in HTTP-only cookies)
- PostgreSQL (psycopg 3)
- Pillow (image uploads)
- django-cors-headers
- drf-spectacular (OpenAPI schema and Swagger UI)
- python-dotenv

## Project Structure

```text
├── apps/
│   ├── accounts/      # Users, roles, auth (JWT cookies, CSRF), profile, staff and user management, email verification, password reset
│   ├── categories/    # Bilingual issue categories (Superadmin-managed), seed_categories command
│   ├── geography/     # District → Municipality → Ward models, read API, seed_geography command
│   └── issues/        # Issues, images, votes, comments, flags, subscriptions, notifications,
│                      # assignment, status and assignment history, reopening, feedback, map, dashboard
├── config/            # Django settings (environment-driven deployment options) and root URLs
├── requirements/
│   └── base.txt       # Dependency list used for setup
├── .env.example
├── manage.py
└── README.md
```

## Local Setup

### 1. Clone the repository

```bash
git clone https://github.com/Avinto-Foundation/CrowdsourcedCityIssueReporter-Backend.git
cd CrowdsourcedCityIssueReporter-Backend
```

### 2. Create and activate a virtual environment

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```bash
pip install -r requirements/base.txt
```

### 4. Configure environment variables

Copy `.env.example` to `.env` and fill in your values:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Django secret key |
| `DEBUG` | `True` for local development |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection |
| `FRONTEND_URL` | Frontend address used in emailed links (default `http://localhost:5173`) |

For deployment, see [Deployment Settings](#deployment-settings).

### 5. Configure PostgreSQL

Create a PostgreSQL database that matches the credentials in `.env`.

### 6. Apply migrations

```bash
python manage.py migrate
```

This also creates the four roles (Registered User, Municipality Staff, District Admin and Superadmin) and marks any accounts that existed before email verification as verified.

### 7. Load Kathmandu Valley geography

```bash
python manage.py seed_geography            # add --dry-run to preview
```

This loads the three districts, 21 municipalities and their wards, with English and Nepali names.

### 8. Load the issue categories

```bash
python manage.py seed_categories            # add --dry-run to preview
```

This adds the seven default categories (Roads and Footpaths, Waste Management, Water Supply, Drainage and Sewage, Streetlights, Public Infrastructure, and Others) with English and Nepali names and descriptions. Categories are listed by `display_order`, then by English name; Others has `display_order` 100 so it comes last. Categories that already exist are left unchanged, so it is safe to run again. Superadmins can add, edit or deactivate categories afterwards.

### 9. Create the first Superadmin

```bash
python manage.py createsuperuser
```

You will be asked for a username, email, full name and password. The account is created with the Superadmin role and a verified email, so it can log in straight away.

### 10. Run the development server

```bash
python manage.py runserver
```

The API is available at `http://127.0.0.1:8000/`. The Django admin is at `/admin/`.

### 11. Run the tests

The tests use pytest with pytest-django:

```bash
pytest
```

Run one app or one test class with, for example, `pytest apps/issues/tests.py` or `pytest apps/issues/tests.py::IssueDownvoteTests`. `python manage.py test` runs the same tests.

The tests need a PostgreSQL user that is allowed to create a test database.

## Dates and Times

- All timestamps are stored and returned in UTC (ISO 8601). The frontend converts them to Nepal Time and Bikram Sambat for display.
- Calendar dates sent to the API (`date_from`, `date_to`, `start_date`, `end_date`) and the dashboard's `week` and `month` periods use Nepal Time (UTC+05:45) days. Weeks start on Monday.

## Authentication Notes for the Frontend

- Login sets `access_token` (15 minutes) and `refresh_token` (7 days) as HTTP-only cookies.
- An expired or invalid access cookie is treated as a guest on public endpoints. Endpoints that require a login return 401 with code `token_not_valid`; call `refresh/` and retry.
- Call `GET /api/auth/csrf/` first, then send the token in the `X-CSRFToken` header on every POST, PUT, PATCH and DELETE request.
- Send requests with credentials included (`credentials: 'include'` / `withCredentials: true`).
- CORS allows `http://localhost:5173` and `http://127.0.0.1:5173` (Vite default).
- Users with an unverified email are treated as guests. They can browse, but cannot log in or perform account actions.
- Emails are printed to the console in development (`EMAIL_BACKEND` is the console backend).
- Verification emails link to `FRONTEND_URL/verify-email?token=…`. The frontend page sends the token to `GET /api/auth/verify-email/?token=…`; the link expires after 24 hours.
- Password reset emails link to `FRONTEND_URL/reset-password?uid=…&token=…`. The frontend page should send `uid` and `token` with the new password to `POST /api/auth/password-reset/confirm/`. The request always gets the same answer, even if the email cannot be sent (the failure is logged instead), so it never reveals whether an account exists.

## API Endpoints

Interactive documentation for every endpoint is available while the server is running:

- Swagger UI: `http://127.0.0.1:8000/api/docs/`
- OpenAPI schema: `http://127.0.0.1:8000/api/schema/`

To use authenticated endpoints from Swagger UI, log in first through `POST /api/auth/login/` so the browser holds the cookies. Swagger UI loads its scripts from a CDN, so the page needs internet access.

The tables below summarise the endpoints.

All routes are under `/api/`. "Public" means no login is needed.

### Accounts — `/api/auth/`

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `register/` | Public | Register a resident account; sends a verification email (if it cannot be sent, no account is created and the response is 503); optional `preferred_language` (`en` default, or `ne`) |
| GET | `verify-email/?token=…` | Public | Verify an email address |
| POST | `resend-verification/` | Public | Resend the verification email |
| POST | `password-reset/` | Public | Email a password reset link (valid for 1 hour, single use) |
| POST | `password-reset/confirm/` | Public | Set a new password with `uid`, `token`, `new_password`, `confirm_new_password`; signs out all sessions |
| POST | `login/` | Public | Log in with email or username; sets cookies |
| GET | `csrf/` | Public | Get a CSRF token |
| POST | `refresh/` | Cookie | Refresh the access token |
| POST | `logout/` | Cookie | Log out and blacklist the refresh token |
| GET, PUT, PATCH | `profile/` | Logged in | View or update own profile; includes `preferred_language` (`en` or `ne`) and the read-only `role` name, as login returns it |
| POST | `change-password/` | Logged in | Change own password |
| GET | `manage-users/` | Superadmin, District Admin | List users within scope |
| PATCH | `manage-users/<id>/status/` | Superadmin, District Admin | Suspend or reactivate a user |
| POST | `create-staff/` | Superadmin | Create a Municipality Staff or District Admin account |

### Geography — `/api/geography/`

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `districts/` | Public | List districts |
| GET | `municipalities/?district_id=` | Public | List municipalities |
| GET | `wards/?municipality_id=` | Public | List wards |

### Categories — `/api/categories/`

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/` | Public | List categories (only active ones for non-Superadmins) |
| POST | `/` | Superadmin | Create a category |
| GET | `<id>/` | Public | Category detail |
| PUT, PATCH, DELETE | `<id>/` | Superadmin | Update or delete a category |

### Issues — `/api/issues/`

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/` | Public | List issues; filters: `category`, `district`, `municipality`, `ward`, `status`, `search`; `sort` = `newest`, `oldest`, `priority`, `most_upvoted`, `recently_updated` |
| GET | `<id>/` | Public | Issue detail (approximate location). For a signed-in user it also says whether they voted (`user_vote`), follow it (`is_subscribed`), flagged it (`has_flagged`) or reported it (`is_reporter`), and whether it is hidden (`is_hidden`; only the reporter and responsible staff can open a hidden issue). The reporter is also told until when they can ask to reopen it (`reopen_deadline`, only while Resolved), whether a reopening request is pending (`has_pending_reopen_request`) and whether they gave feedback (`has_given_feedback`) |
| GET | `map/` | Public | Map markers; same filters plus `min_lat`, `max_lat`, `min_lng`, `max_lng`, `date_from`, `date_to` (YYYY-MM-DD) |
| GET | `heatmap/` | Public | Issue counts per grid cell (`points` with `latitude`, `longitude`, `count`, plus `max_count`); map filters plus `precision` 1–2 decimal places (default 2, about 1.1 km; never finer than public locations). The map-area filter (`min_lat`, `max_lat`, `min_lng`, `max_lng`) on `map/` and `heatmap/` matches the rounded public location, not the exact one |
| GET | `mine/` | Registered User | Own submitted issues, newest first (exact location) |
| GET | `admin/` | District Admin (own district), Superadmin | All issues with reporter, assignee and exact location; public filters plus `assigned_to`, `unassigned=true/false`, `priority`, `inactive_days` (open issues not updated in that many days), `hidden`, `flagged` (has pending flags) |
| GET | `admin/<id>/` | District Admin (own district), Superadmin, Municipality Staff (own municipality) | Full issue details with reporter, assignee and exact location |
| GET | `assigned/` | Municipality Staff | Issues assigned to you, with public filters and sorting |
| GET | `following/` | Registered User | Followed issues, most recently followed first |
| POST | `create/` | Registered User | Report an issue; location must be inside the Kathmandu Valley (`ISSUE_LOCATION_BOUNDS` in settings) |
| POST | `check-duplicates/` | Registered User | Find same-category issues within 100 m |
| GET, PUT, PATCH, DELETE | `<id>/edit-delete/` | Reporter | Edit or delete own issue while Submitted or Under Review |
| GET | `<id>/images/` | Public | List image metadata. Hidden issues: reporter and responsible staff only |
| POST | `<id>/images/` | Reporter / assigned staff / admins | Upload a JPEG, PNG or WebP image (`image_type` = `Reporter` or `Progress`; max 3 each, 5 MB). Hidden issues accept no new images |
| GET | `images/<id>/` | Public | Image file. Images of hidden issues: reporter and responsible staff only |
| DELETE | `images/<id>/delete/` | Reporter | Delete own reporter image while editable |
| POST | `<id>/vote/` | Registered User | Vote (`vote_type`: `Up` (default) or `Down`); sending the other type switches the vote |
| DELETE | `<id>/unvote/` | Registered User | Remove your vote |
| GET | `<id>/comments/` | Public | List comments |
| POST | `<id>/comments/` | Registered User | Add a comment |
| GET, PUT, PATCH, DELETE | `comments/<id>/` | Comment author | Manage own comment |
| POST | `comments/<id>/remove/` | District Admin (own district), Superadmin | Remove a comment (optional `reason`); hidden from the thread and the author is notified |
| POST | `<id>/flag/` | Registered User | Flag an issue (`reason`: `Inappropriate`, `Fake`, `Duplicate` or `Misleading`; optional `details`) |
| GET | `flags/` | District Admin (own district), Superadmin | Flags with issue, flagger and review details; filter by `status`, `reason` |
| PATCH | `flags/<id>/review/` | District Admin (own district), Superadmin | Review a pending flag (`status`: `Reviewed` or `Dismissed`; optional `hide_issue`, `notes`) |
| PATCH | `<id>/visibility/` | District Admin (own district), Superadmin | Hide or restore an issue (`is_hidden`) |
| POST | `<id>/subscribe/` | Registered User | Follow an issue |
| DELETE | `<id>/unsubscribe/` | Registered User | Unfollow an issue |
| GET | `notifications/` | Logged in | List own notifications |
| GET | `notifications/unread-count/` | Logged in | Number of unread notifications |
| PATCH | `notifications/read-all/` | Logged in | Mark all own notifications as read |
| PATCH | `notifications/<id>/read/` | Logged in | Mark a notification as read |
| PATCH | `<id>/assign/` | District Admin (own district), Superadmin | Assign or reassign to active Municipality Staff of the issue's municipality (`assigned_to` required; not allowed once Resolved or Closed) |
| GET | `<id>/assignable-staff/` | District Admin (own district), Superadmin | Active Municipality Staff of the issue's municipality who can be assigned it (`id`, `full_name`, `username`, `open_issue_count`), fewest open assigned issues first |
| GET | `<id>/priority-history/` | Public | Priority timeline, oldest first; responsible staff and admins also see who made each change and remarks. Hidden issues: reporter and responsible staff only |
| PATCH | `<id>/priority/` | District Admin (own district), Superadmin | Change priority (`priority`, optional `remarks`); recorded in history and notified |
| GET | `<id>/status-history/` | Public | Status timeline, oldest first; each entry has an `entry_type` (`Status Change` or `Reopen Rejected`); responsible staff and admins also see who made each change and remarks. Hidden issues: reporter and responsible staff only |
| GET | `<id>/assignment-history/` | District Admin (own district), Superadmin, Municipality Staff (own municipality) | Every assignment and reassignment, oldest first |
| PATCH | `<id>/status/` | Assigned Municipality Staff | Assigned → In Progress → Resolved |
| PATCH | `<id>/admin-status/` | District Admin (own district), Superadmin | Submitted → Under Review, or Resolved → Closed once the 7-day reopening period has ended with no pending request |
| POST | `<id>/reopen/` | Reporter | Request reopening within 7 days of resolution |
| GET | `reopen-requests/` | District Admin (own district), Superadmin | List reopening requests for review, newest first; filter with `status` (Pending, Approved, Rejected) and `issue` (an issue id) |
| PATCH | `reopen-requests/<id>/review/` | District Admin (own district), Superadmin | Approve or reject a reopening request. Approval returns the issue to Under Review; both decisions are recorded in the status history (a rejection as a `Reopen Rejected` entry that leaves the issue Resolved) |
| POST | `<id>/feedback/` | Reporter | Rate (1–5) and comment on a resolved issue |
| GET | `dashboard/?period=all\|week\|month\|custom` | Staff and admins (scoped) | Dashboard statistics (`start_date`, `end_date` for `custom`); includes `most_affected_areas` (top 5 wards and municipalities ranked by total issues, then open issues) and `resolution` (resolution rate, average/fastest/slowest resolution hours, open issue ages, longest waiting issues, by category and municipality) |

## Deployment Settings

Leave these unset for local development; the defaults match the local setup. Set them in the server's environment (or `.env`) before deploying:

| Variable | Purpose | Default |
|---|---|---|
| `DEBUG` | Must be `False` in production | `False` |
| `ALLOWED_HOSTS` | Comma-separated host names the API is served from, e.g. `api.example.com` | empty (local only) |
| `CORS_ALLOWED_ORIGINS` | Comma-separated frontend origins, e.g. `https://app.example.com` | `http://localhost:5173`, `http://127.0.0.1:5173` |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated origins allowed to send CSRF-protected requests | same as `CORS_ALLOWED_ORIGINS` |
| `AUTH_COOKIE_SECURE` | `True` to send login and CSRF cookies over HTTPS only | `False` |
| `AUTH_COOKIE_SAMESITE` | `Lax`, `Strict` or `None`; use `None` only when the frontend is on a different site (requires `AUTH_COOKIE_SECURE=True`) | `Lax` |

Run `python manage.py check --deploy` on the server. It still reports HTTPS redirect and HSTS, which depend on how the server handles HTTPS.

## Security

- Never commit `.env` or expose secret keys and database credentials.
- Use `.env.example` as the environment configuration template.

## Project Status (24 December 2026)

- **Built:** accounts and role-based access, saved language preference (English or Nepali), email verification, password reset, staff and user management, geography (with seed data and API), categories, issue reporting (limited to the Kathmandu Valley), images, duplicate detection, search, filters and sorting, map data, heatmap data, assignment, priority changes, closing issues, status history (public timeline), assignment history, priority history, reopening (with an admin review list), feedback, upvotes and downvotes, comments, flags and flag moderation (hidden issues are removed from public lists, the map and the public detail page, and accept no new votes, comments, flags or follows), comment moderation, subscriptions, in-app notifications (submission, assignment, status changes, resolution, comments, reopening decisions), my issues and followed issues, admin and staff issue lists, dashboards with resolution statistics, interactive API documentation.

See the project's requirements baseline document for the item-by-item status.
