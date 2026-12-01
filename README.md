# COMP 3613 Job Board - HireBoard

HireBoard is a job board developed by the NullPointers group using the FastStart starter.

Graduates can browse and apply for jobs, employers can manage listings and applications, and admins can approve listings and assign account roles.

## Live Website

https://job-board-oubq.onrender.com

The website is hosted on Render using a PostgreSQL database. It may take longer to load after being inactive for a while.
## Quick start

Python 3.12 is recommended for this project.

```text
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # Windows: Copy-Item .env.example .env
python manage.py init --no-drop
python manage.py run
```

Use `--no-drop` to keep existing database data.

Open http://127.0.0.1:5000 — SSR auth shell; scenario JSON under `/api` and OpenAPI at `/docs`.

## Deployment

The application was deployed on Render using the render.yaml file.

- Connected the GitHub repository to Render.
- Created a Blueprint using the main branch.
- Deployed the web service and PostgreSQL database.
- Configured the database connection using DATABASE_URI.

Render automatically redeploys the website when changes are merged into main if auto-deploy is enabled.
## Website and API login

The website's `/login` form uses **username and password**. The JSON API's
`POST /api/auth/login` uses **email and password**; an email address will not
work in the website's username field.

`python manage.py init` seeds these demo accounts (also seeded on first startup
when the database is empty):

| Website username | API email | Password | Role / programme |
| --- | --- | --- | --- |
| `admin` | `admin@example.com` | `admin-dev` | administrator |
| `grad.dcit` | `grad.dcit@example.com` | `grad-dev` | graduate / DCIT |
| `grad.other` | `grad.other@example.com` | `grad-dev` | graduate / OTHER |
| `employer` | `employer@example.com` | `employer-dev` | employer |
| `employer2` | `employer2@example.com` | `employer-dev` | employer |

These are public demonstration credentials. Replace them before using a
deployment for real users or private data. The optional `/config` console uses
the separate `CONFIG_PASSWORD`, not a website username or these passwords.

### New account roles

Registration always creates a `regular_user` with no graduate programme.
An administrator signs in with username `admin` and opens **Account roles** on
`/admin`, verifies the person's details, and assigns either **employer** or
**graduate**. For graduates the administrator must choose the verified
programme, **DCIT** or **OTHER**. Only DCIT graduates may apply or subscribe to
job alerts; OTHER graduates keep their existing browsing access.

The same workflow is available through the administrator-only
`GET /api/users?unassigned_only=true` and
`PATCH /api/users/{user_id}/role`, with JSON such as
`{"role": "graduate", "programme": "DCIT"}` or `{"role": "employer"}`.
Assignment is one-time: existing roles cannot be reassigned through this
workflow, and it cannot create administrators. Missing users return 404,
already assigned accounts return 409, and invalid roles/programmes or extra
fields return 422. After approval the user can refresh their dashboard;
authorization reads their current database role, rather than trusting the JWT's
role claim. Programme verification is an administrator's manual responsibility.

## Student brief

See [`ASSIGNMENT.md`](ASSIGNMENT.md) and [`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md).

## Tests

```bash
python -m pytest tests -q
python -m ruff check app tests
node --check app/static/js/app.js
git diff --check
```

## API authentication and authorization

Protected job-board API routes derive the acting user from the signed
`access_token` cookie issued by `/login` or `/api/auth/login`. Do not send an
`actor_id` to choose an identity; authorization uses the authenticated user,
and employers can access applicant data or change application status only for
their own listings. Administrators may review listings and access authorized
applicant export functions, but cannot transition application statuses.

`GET /api/users` is restricted to authenticated administrators. Authentication
failures under `/api` return JSON with status 401 and `WWW-Authenticate`;
authenticated users without the required permission receive 403. The website's
sign-in-required page also returns status 401.

### Cookies and CSRF

Authentication and signed session cookies use `HttpOnly`, `SameSite=Lax` and
`Path=/`. Both also use `Secure` when `ENV` is `production`/`prod` or Render
sets `RENDER=true`. Local development over HTTP still works with
`ENV=development`. Render's existing HTTPS proxy, health check and generated
`SECRET_KEY` need no configuration changes. Restart after changing deployment
cookie settings, since session middleware is configured at startup.

All POST, PUT, PATCH and DELETE requests require a session-bound CSRF token,
including login, registration, logout and `/config` actions. Website forms and
dashboard requests supply it automatically. Sign-out is now `POST /logout`;
GET requests cannot sign a user out. This follows the
[OWASP CSRF token guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html).

API clients must keep cookies, obtain a token from `GET /api/auth/csrf`, and
send it in `X-CSRF-Token` on every write. Login rotates the token and returns
the replacement as `csrf_token`; use that replacement for subsequent writes.
Tokens are also rotated on website login and cleared on logout. Missing,
invalid or expired-session tokens return 403 before the operation runs.
For example:

```python
import httpx

with httpx.Client(base_url="http://127.0.0.1:5000") as client:
    token = client.get("/api/auth/csrf").json()["csrf_token"]
    login = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "admin-dev"},
        headers={"X-CSRF-Token": token},
    )
    login.raise_for_status()
    token = login.json()["csrf_token"]
    print(client.get("/api/users?unassigned_only=true").json())
    # Subsequent writes: headers={"X-CSRF-Token": token}
```

In `/docs`, execute `GET /api/auth/csrf`, copy its token into the
`x-csrf-token` header input for login, then use the replacement token from the
login response on later writes. Postman and other clients need the same cookie
jar and header; CSRF tokens are never query parameters.

Successful application status changes are written atomically to
`ApplicationStatusHistory`, including the previous status, new status, actor,
and UTC timestamp. Failed or unchanged transitions do not create history.
