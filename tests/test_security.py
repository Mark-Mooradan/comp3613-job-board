"""Sprint 3 regressions against the full application, cookies and CSRF included."""

import json
import time
from datetime import timedelta
from html.parser import HTMLParser
from http.cookies import SimpleCookie
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import clear_settings_cache, get_settings
from app.database import get_session
from app.main import create_app
from app.models.application import Application
from app.models.application_status_history import ApplicationStatusHistory
from app.models.listing import Listing
from app.models.notification import Notification
from app.models.subscription import Subscription
from app.models.user import User
from app.repositories.user import UserRepository
from app.schemas.user import RoleAssignment
from app.seed import USERS
from app.services import applications, board_auth, listings
from app.services.user_service import UserService
from app.utilities.security import (
    create_access_token,
    encrypt_password,
    verify_password,
)

ADMIN, GRADUATE, INELIGIBLE, EMPLOYER, OTHER_EMPLOYER, UNASSIGNED = range(1, 7)
DETAILS = {
    "title": "Developer",
    "company": "Example Ltd",
    "description": "Build software",
    "apply_mode": "collect",
    "deadline": "2099-12-31",
}


@pytest.fixture(scope="module")
def password_hashes():
    return {password: encrypt_password(password) for password in {u[2] for u in USERS}}


@pytest.fixture
def security_clients(test_session, monkeypatch, password_hashes):
    engine = test_session.get_bind()
    for service in (applications, board_auth, listings):
        monkeypatch.setattr(service, "engine", engine)
    for user_id, account in enumerate(USERS, start=1):
        username, email, password, role, programme, field, resume = account
        test_session.add(
            User(
                id=user_id,
                username=username,
                email=email,
                password=password_hashes[password],
                role=role,
                programme=programme,
                field_preference=field,
                resume_text=resume,
            )
        )
    test_session.add(
        User(
            id=UNASSIGNED,
            username="new-user",
            email="new-user@example.com",
            password=password_hashes["grad-dev"],
            role="regular_user",
        )
    )
    test_session.add(Listing(id=1, employer_id=EMPLOYER, status="published", **DETAILS))
    test_session.commit()
    clients = []

    def make_client(*, environment="development", render=False):
        monkeypatch.setenv("ENV", environment)
        if render:
            monkeypatch.setenv("RENDER", "true")
        else:
            monkeypatch.delenv("RENDER", raising=False)
        clear_settings_cache()
        application = create_app()

        def override_session():
            with Session(engine) as session:
                yield session

        application.dependency_overrides[get_session] = override_session
        # No lifespan: startup seeding must not touch the developer's database.
        client = TestClient(application, base_url="https://testserver")
        clients.append(client)
        return client

    yield make_client, engine
    for client in clients:
        client.close()
    clear_settings_cache()


@pytest.fixture
def client(security_clients):
    make_client, _ = security_clients
    return make_client()


def csrf_headers(client):
    response = client.get("/api/auth/csrf")
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def authenticate(client, user_id, *, claimed_role="untrusted"):
    client.cookies.set(
        "access_token", create_access_token({"sub": str(user_id), "role": claimed_role})
    )


def write(client, method, path, **kwargs):
    return client.request(method, path, headers=csrf_headers(client), **kwargs)


def stored_user(engine, user_id):
    with Session(engine) as session:
        return session.get(User, user_id).model_dump()


def assert_no_application_activity(engine):
    with Session(engine) as session:
        for model in (
            Application,
            ApplicationStatusHistory,
            Notification,
            Subscription,
        ):
            assert session.exec(select(model)).all() == []


@pytest.mark.parametrize(
    "path",
    [
        "/api/users",
        "/api/users?unassigned_only=true",
        "/api/admin/listings/pending",
        "/api/graduates/applications",
        "/api/graduates/notifications",
        "/api/listings/1/applicants",
        "/api/applications/1/history",
    ],
)
def test_anonymous_api_requests_return_json_401(client, path):
    response = client.get(path, headers={"Accept": "text/html"})
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"detail": "Could not validate credentials"}
    assert response.headers["www-authenticate"] == "Bearer"
    assert "location" not in response.headers


@pytest.mark.parametrize(
    "user_id", [GRADUATE, INELIGIBLE, EMPLOYER, OTHER_EMPLOYER, UNASSIGNED]
)
def test_user_directory_is_admin_only_and_claims_cannot_elevate(client, user_id):
    authenticate(client, user_id, claimed_role="admin")
    for path in ("/api/users", "/api/users?unassigned_only=true", "/admin"):
        response = client.get(path)
        assert response.status_code == 403
        if path == "/admin":
            assert response.headers["content-type"].startswith("text/html")
            assert "Administrator access required" in response.text
        else:
            assert response.json() == {"detail": "Administrator access required"}


def test_administrator_gets_only_public_user_fields(client):
    authenticate(client, ADMIN)
    response = client.get("/api/users")
    assert response.status_code == 200
    assert len(response.json()) == 6
    assert all(set(user) == {"id", "username", "email"} for user in response.json())
    pending = client.get("/api/users?unassigned_only=true")
    assert [user["id"] for user in pending.json()] == [UNASSIGNED]


@pytest.mark.parametrize(
    "case",
    [
        "malformed",
        "expired",
        "no-exp",
        "no-sub",
        "bad-sub",
        "huge-sub",
        "zero",
        "deleted",
        "tampered",
    ],
)
def test_invalid_credentials_always_return_json_401(client, case):
    if case == "malformed":
        token = "not-a-jwt"
    elif case == "expired":
        token = create_access_token({"sub": "1"}, expires_delta=timedelta(seconds=-1))
    elif case == "no-exp":
        token = jwt.encode(
            {"sub": "1"},
            get_settings().secret_key,
            algorithm=get_settings().jwt_algorithm,
        )
    elif case == "no-sub":
        token = create_access_token({"role": "admin"})
    else:
        subject = {
            "bad-sub": "admin",
            "huge-sub": str(2**64),
            "zero": "0",
            "deleted": "999",
            "tampered": "1",
        }[case]
        token = create_access_token({"sub": subject, "role": "admin"})
        if case == "tampered":
            token = token[:-8] + "tampered"
    client.cookies.set("access_token", token)
    response = client.get("/api/users")
    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}
    assert response.headers["www-authenticate"] == "Bearer"


def test_website_unauthorized_page_preserves_401(client):
    response = client.get("/app")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("text/html")
    assert "Return to sign in" in response.text


@pytest.mark.parametrize("account", USERS, ids=[account[0] for account in USERS])
def test_seeded_website_login_uses_username(client, account):
    username, email, password, role, *_ = account
    denied = write(
        client, "POST", "/login", data={"username": email, "password": password}
    )
    assert denied.status_code == 200  # Followed back to the sign-in form.
    assert "Incorrect username or password" in denied.text
    assert "access_token" not in client.cookies
    response = write(
        client, "POST", "/login", data={"username": username, "password": password}
    )
    assert response.status_code == 200
    assert response.url.path == ("/admin" if role == "admin" else "/app")
    assert f'data-role="{role}"' in response.text
    assert "access_token" in client.cookies


@pytest.mark.parametrize("account", USERS, ids=[account[0] for account in USERS])
def test_seeded_api_login_uses_email(client, account):
    username, email, password, role, *_ = account
    denied = write(
        client,
        "POST",
        "/api/auth/login",
        json={"email": username, "password": password},
    )
    assert denied.status_code == 401
    assert denied.json() == {"detail": "invalid credentials"}
    assert denied.headers["www-authenticate"] == "Bearer"
    response = write(
        client, "POST", "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    assert response.json()["user"]["role"] == role
    assert "password" not in response.json()["user"]
    assert len(response.json()["csrf_token"]) >= 40


def test_csrf_tokens_are_private_uncached_and_session_bound(security_clients):
    make_client, _ = security_clients
    first, second = make_client(), make_client()
    response = first.get("/api/auth/csrf")
    token = response.json()["csrf_token"]
    assert len(token) >= 40
    assert response.headers["cache-control"] == "no-store"
    assert csrf_headers(first)["X-CSRF-Token"] == token
    assert csrf_headers(second)["X-CSRF-Token"] != token
    denied = second.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": token},
        json={"email": "admin@example.com", "password": "admin-dev"},
    )
    assert denied.status_code == 403
    assert "access_token" not in second.cookies


@pytest.mark.parametrize("invalid_session", ["tampered", "expired"])
def test_csrf_rejects_tampered_or_expired_signed_sessions(
    client, monkeypatch, invalid_session
):
    if invalid_session == "expired":
        with monkeypatch.context() as clock:
            clock.setattr(
                "itsdangerous.TimestampSigner.get_timestamp",
                lambda self: int(time.time()) - 15 * 24 * 60 * 60,
            )
            headers = csrf_headers(client)
    else:
        headers = csrf_headers(client)
        client.cookies.clear()
        client.cookies.set("session", "tampered-session-signature")
    response = client.post(
        "/api/auth/login",
        headers=headers,
        json={"email": "admin@example.com", "password": "admin-dev"},
    )
    assert response.status_code == 403
    assert "access_token" not in client.cookies


@pytest.mark.parametrize("supplied", [None, "wrong", "\u00e9"])
@pytest.mark.parametrize(
    "path", ["/login", "/register", "/api/auth/login", "/logout", "/config/login"]
)
def test_authentication_actions_reject_missing_or_invalid_csrf(
    client, security_clients, path, supplied
):
    _, engine = security_clients
    csrf_headers(client)
    data = {
        "username": "attacker",
        "email": "attacker@example.com",
        "password": "admin-dev",
    }
    if supplied is not None:
        data["csrf_token"] = supplied
    response = client.post(path, data=data, follow_redirects=False)
    assert response.status_code == 403
    if path.startswith("/api/"):
        assert "CSRF" in response.json()["detail"]
    else:
        assert response.headers["content-type"].startswith("text/html")
        assert "CSRF" in response.text
    assert "access_token" not in client.cookies
    with Session(engine) as session:
        assert len(session.exec(select(User)).all()) == 6


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/api/employer/listings", DETAILS),
        ("PUT", "/api/employer/listings/1", DETAILS),
        ("PATCH", f"/api/users/{UNASSIGNED}/role", {"role": "employer"}),
        ("POST", "/api/admin/listings/1/publish", {}),
        (
            "POST",
            "/api/graduates/applications",
            {"listing_id": 1, "cover_letter": "Hello"},
        ),
        ("POST", "/api/applications/1/transition", {"action": "mark_reviewed"}),
    ],
)
def test_api_writes_cannot_bypass_csrf(client, security_clients, method, path, body):
    _, engine = security_clients
    authenticate(client, ADMIN)
    token = csrf_headers(client)["X-CSRF-Token"]
    response = client.request(method, path, params={"csrf_token": token}, json=body)
    assert response.status_code == 403
    assert stored_user(engine, UNASSIGNED)["role"] == "regular_user"
    assert_no_application_activity(engine)


def test_login_rotates_csrf_and_rejects_previous_token(client):
    previous = csrf_headers(client)["X-CSRF-Token"]
    login = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": previous},
        json={"email": "admin@example.com", "password": "admin-dev"},
    )
    current = login.json()["csrf_token"]
    assert current != previous
    path = f"/api/users/{UNASSIGNED}/role"
    denied = client.patch(
        path, headers={"X-CSRF-Token": previous}, json={"role": "employer"}
    )
    assert denied.status_code == 403
    approved = client.patch(
        path, headers={"X-CSRF-Token": current}, json={"role": "employer"}
    )
    assert approved.status_code == 200


@pytest.mark.parametrize("multipart", [False, True])
def test_form_csrf_tokens_work_without_headers(client, multipart):
    token = csrf_headers(client)["X-CSRF-Token"]
    data = {"username": "admin", "password": "admin-dev", "csrf_token": token}
    kwargs = (
        {"files": {key: (None, value) for key, value in data.items()}}
        if multipart
        else {"data": data}
    )
    response = client.post("/login", follow_redirects=False, **kwargs)
    assert response.status_code == 303
    assert response.headers["location"].endswith("/admin")
    assert csrf_headers(client)["X-CSRF-Token"] != token


def test_logout_requires_post_and_csrf_and_clears_session(client):
    assert (
        write(
            client,
            "POST",
            "/api/auth/login",
            json={"email": "admin@example.com", "password": "admin-dev"},
        ).status_code
        == 200
    )
    old_token = csrf_headers(client)["X-CSRF-Token"]
    assert client.get("/logout").status_code == 405
    assert client.post("/logout").status_code == 403
    assert client.get("/api/users").status_code == 200
    response = client.post(
        "/logout", headers={"X-CSRF-Token": old_token}, follow_redirects=False
    )
    assert response.status_code == 303
    assert "access_token" not in client.cookies
    assert "session" not in client.cookies
    assert client.get("/api/users").status_code == 401
    assert csrf_headers(client)["X-CSRF-Token"] != old_token


@pytest.mark.parametrize(
    "environment,render,secure",
    [
        ("production", False, True),
        ("prod", False, True),
        ("development", True, True),
        ("development", False, False),
    ],
)
def test_login_and_logout_cookie_flags(security_clients, environment, render, secure):
    make_client, _ = security_clients
    client = make_client(environment=environment, render=render)
    login = write(
        client,
        "POST",
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "admin-dev"},
    )
    assert login.status_code == 200
    cookies = SimpleCookie()
    for header in login.headers.get_list("set-cookie"):
        cookies.load(header)
    for name in ("access_token", "session"):
        cookie = cookies[name]
        assert cookie["httponly"]
        assert cookie["samesite"].lower() == "lax"
        assert bool(cookie["secure"]) is secure
        assert cookie["path"] == "/"
        assert not cookie["domain"]
    logout = write(client, "POST", "/logout", follow_redirects=False)
    deleted = SimpleCookie()
    for header in logout.headers.get_list("set-cookie"):
        deleted.load(header)
    assert deleted["access_token"]["max-age"] == "0"
    assert bool(deleted["access_token"]["secure"]) is secure
    assert bool(deleted["session"]["secure"]) is secure


def test_http_development_and_render_health_check(security_clients):
    make_client, _ = security_clients
    client = make_client()
    response = client.get("http://testserver/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert "set-cookie" not in response.headers
    token = client.get("http://testserver/api/auth/csrf").json()["csrf_token"]
    response = client.post(
        "http://testserver/api/auth/login",
        headers={"X-CSRF-Token": token},
        json={"email": "admin@example.com", "password": "admin-dev"},
    )
    assert response.status_code == 200
    assert client.get("http://testserver/api/users").status_code == 200


def test_registration_cannot_self_assign_role_or_programme(client, security_clients):
    _, engine = security_clients
    response = write(
        client,
        "POST",
        "/register",
        data={
            "username": "alice",
            "email": "alice@example.com",
            "password": "new-password",
            "role": "admin",
            "programme": "DCIT",
            "id": ADMIN,
        },
    )
    assert response.status_code == 200
    assert response.url.path == "/login"
    with Session(engine) as session:
        user = session.exec(select(User).where(User.username == "alice")).one()
        assert user.role == "regular_user"
        assert user.programme is None
        assert user.id != ADMIN
        assert verify_password("new-password", user.password)
    login = write(
        client, "POST", "/login", data={"username": "alice", "password": "new-password"}
    )
    assert login.status_code == 200
    assert "Account setup" in login.text
    assert client.get("/api/users").status_code == 403


@pytest.mark.parametrize(
    "actor", [GRADUATE, INELIGIBLE, EMPLOYER, OTHER_EMPLOYER, UNASSIGNED]
)
def test_non_administrators_cannot_assign_roles(client, security_clients, actor):
    _, engine = security_clients
    before = stored_user(engine, UNASSIGNED)
    authenticate(client, actor, claimed_role="admin")
    response = write(
        client,
        "PATCH",
        f"/api/users/{UNASSIGNED}/role",
        json={"role": "graduate", "programme": "DCIT"},
    )
    assert response.status_code == 403
    assert stored_user(engine, UNASSIGNED) == before


def test_anonymous_assignment_with_valid_csrf_returns_401(client, security_clients):
    _, engine = security_clients
    response = write(
        client, "PATCH", f"/api/users/{UNASSIGNED}/role", json={"role": "employer"}
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}
    assert stored_user(engine, UNASSIGNED)["role"] == "regular_user"


@pytest.mark.parametrize(
    "body",
    [
        {"role": "admin"},
        {"role": "regular_user"},
        {"role": "unknown"},
        {"role": "graduate"},
        {"role": "graduate", "programme": "UNKNOWN"},
        {"role": "graduate", "programme": "dcit"},
        {"role": "employer", "programme": "DCIT"},
        {"role": "employer", "actor_id": ADMIN},
        {"role": "employer", "password": "new-password"},
        {"role": "employer", "id": ADMIN},
    ],
)
def test_assignment_rejects_invalid_roles_programmes_and_extra_fields(
    client, security_clients, body
):
    _, engine = security_clients
    authenticate(client, ADMIN)
    before = stored_user(engine, UNASSIGNED)
    response = write(client, "PATCH", f"/api/users/{UNASSIGNED}/role", json=body)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert stored_user(engine, UNASSIGNED) == before


@pytest.mark.parametrize(
    "user_id", [ADMIN, GRADUATE, INELIGIBLE, EMPLOYER, OTHER_EMPLOYER, 999]
)
def test_assignment_cannot_modify_existing_roles_or_missing_users(
    client, security_clients, user_id
):
    _, engine = security_clients
    authenticate(client, ADMIN)
    before = stored_user(engine, user_id) if user_id != 999 else None
    response = write(
        client,
        "PATCH",
        f"/api/users/{user_id}/role",
        json={"role": "graduate", "programme": "DCIT"},
    )
    assert response.status_code == (404 if user_id == 999 else 409)
    if before:
        assert stored_user(engine, user_id) == before


@pytest.mark.parametrize(
    "role,programme", [("employer", None), ("graduate", "DCIT"), ("graduate", "OTHER")]
)
def test_administrator_assigns_initial_role_once(
    client, security_clients, role, programme
):
    make_client, engine = security_clients
    applicant = make_client()
    authenticate(applicant, UNASSIGNED, claimed_role="regular_user")
    authenticate(client, ADMIN)
    response = write(
        client,
        "PATCH",
        f"/api/users/{UNASSIGNED}/role",
        json={"role": role, "programme": programme},
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": UNASSIGNED,
        "username": "new-user",
        "email": "new-user@example.com",
        "role": role,
        "programme": programme,
    }
    assert client.get("/api/users?unassigned_only=true").json() == []
    page = applicant.get("/app")
    assert page.status_code == 200
    assert f'data-role="{role}"' in page.text
    before = stored_user(engine, UNASSIGNED)
    retry = write(
        client, "PATCH", f"/api/users/{UNASSIGNED}/role", json={"role": "employer"}
    )
    assert retry.status_code == 409
    assert stored_user(engine, UNASSIGNED) == before


@pytest.mark.parametrize("programme,status", [("DCIT", 200), ("OTHER", 403)])
def test_assigned_graduate_preserves_programme_eligibility(
    client, security_clients, programme, status
):
    make_client, engine = security_clients
    authenticate(client, ADMIN)
    assignment = write(
        client,
        "PATCH",
        f"/api/users/{UNASSIGNED}/role",
        json={"role": "graduate", "programme": programme},
    )
    assert assignment.status_code == 200
    graduate = make_client()
    authenticate(graduate, UNASSIGNED, claimed_role="regular_user")
    subscription = write(graduate, "POST", "/api/graduates/subscribe", json={})
    application = write(
        graduate,
        "POST",
        "/api/graduates/applications",
        json={"listing_id": 1, "cover_letter": "Hello", "resume_text": "Skills"},
    )
    assert subscription.status_code == application.status_code == status
    if status == 403:
        assert (
            subscription.json()
            == application.json()
            == {"detail": "programme not eligible"}
        )
        assert_no_application_activity(engine)


def test_database_role_change_revokes_existing_admin_session(client, security_clients):
    _, engine = security_clients
    authenticate(client, ADMIN, claimed_role="admin")
    assert client.get("/api/users").status_code == 200
    with Session(engine) as session:
        admin = session.get(User, ADMIN)
        admin.role = "employer"
        session.add(admin)
        session.commit()
    assert client.get("/api/users").status_code == 403
    response = write(
        client, "PATCH", f"/api/users/{UNASSIGNED}/role", json={"role": "employer"}
    )
    assert response.status_code == 403


def test_competing_role_assignments_cannot_overwrite_first_approval(security_clients):
    _, engine = security_clients
    with Session(engine) as first, Session(engine) as second:
        # Both reviewers fetched the account while it was still unassigned.
        stale_user = second.get(User, UNASSIGNED)
        assert stale_user.role == "regular_user"
        first_service = UserService(UserRepository(first))
        second_service = UserService(UserRepository(second))
        first_service.assign_role(UNASSIGNED, RoleAssignment(role="employer"))
        with pytest.raises(ValueError, match="awaiting role assignment"):
            second_service.assign_role(
                UNASSIGNED, RoleAssignment(role="graduate", programme="DCIT")
            )
    assert stored_user(engine, UNASSIGNED)["role"] == "employer"
    assert stored_user(engine, UNASSIGNED)["programme"] is None


class Forms(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.current = {"method": attrs.get("method", "get").lower(), "tokens": []}
            self.forms.append(self.current)
        if (
            tag == "input"
            and self.current is not None
            and attrs.get("name") == "csrf_token"
        ):
            assert attrs.get("type") == "hidden"
            self.current["tokens"].append(attrs.get("value"))

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


@pytest.mark.parametrize(
    "path", ["/login", "/register", "/admin", "/app", "/config/login", "/config"]
)
def test_all_rendered_post_forms_have_csrf(client, monkeypatch, path):
    monkeypatch.setenv("CONFIG_PASSWORD", "ops-test-password")
    clear_settings_cache()
    authenticate(client, ADMIN)
    if path == "/config":
        assert (
            write(
                client, "POST", "/config/login", data={"password": "ops-test-password"}
            ).status_code
            == 200
        )
    response = client.get(path)
    assert response.status_code == 200
    parser = Forms()
    parser.feed(response.text)
    forms = [form for form in parser.forms if form["method"] == "post"]
    assert forms
    token = csrf_headers(client)["X-CSRF-Token"]
    assert all(form["tokens"] == [token] for form in forms)


@pytest.mark.parametrize(
    "action",
    [
        "restart",
        "reinit-db",
        "seed",
        "ping-db",
        "dispose-pool",
        "clear-cache",
        "toggle-env",
        "set-env",
    ],
)
def test_config_actions_are_csrf_protected_even_when_unlocked(
    client, monkeypatch, action
):
    monkeypatch.setenv("CONFIG_PASSWORD", "ops-test-password")
    clear_settings_cache()
    assert (
        write(
            client, "POST", "/config/login", data={"password": "ops-test-password"}
        ).status_code
        == 200
    )
    response = client.post(
        f"/config/actions/{action}",
        data={"drop": "1", "seed": "1", "mode": "production"},
    )
    assert response.status_code == 403
    assert client.get("/config").status_code == 200
    assert get_settings().env == "development"
    assert write(client, "POST", "/config/actions/ping-db").status_code == 200


def test_full_listing_application_history_and_notification_workflow_with_csrf(
    client, security_clients
):
    make_client, engine = security_clients
    employer, graduate = make_client(), make_client()
    for user_client, email, password in (
        (client, "admin@example.com", "admin-dev"),
        (employer, "employer@example.com", "employer-dev"),
        (graduate, "grad.dcit@example.com", "grad-dev"),
    ):
        response = write(
            user_client,
            "POST",
            "/api/auth/login",
            json={"email": email, "password": password},
        )
        assert response.status_code == 200
    assert write(graduate, "POST", "/api/graduates/subscribe").status_code == 200
    created = write(employer, "POST", "/api/employer/listings", json=DETAILS)
    assert created.status_code == 200
    listing_id = created.json()["listing_id"]
    assert (
        write(client, "POST", f"/api/admin/listings/{listing_id}/reject").status_code
        == 200
    )
    assert (
        write(
            employer,
            "PUT",
            f"/api/employer/listings/{listing_id}",
            json={**DETAILS, "title": "Revised developer"},
        ).status_code
        == 200
    )
    assert (
        write(
            employer, "POST", f"/api/employer/listings/{listing_id}/resubmit"
        ).status_code
        == 200
    )
    assert (
        write(client, "POST", f"/api/admin/listings/{listing_id}/publish").status_code
        == 200
    )
    submitted = write(
        graduate,
        "POST",
        "/api/graduates/applications",
        json={"listing_id": listing_id, "cover_letter": "Hello"},
    )
    assert submitted.status_code == 200
    application_id = submitted.json()["application_id"]
    changed = write(
        employer,
        "POST",
        f"/api/applications/{application_id}/transition",
        json={"action": "mark_reviewed"},
    )
    assert changed.status_code == 200
    history = graduate.get(f"/api/applications/{application_id}/history").json()[
        "history"
    ]
    assert len(history) == 1
    assert history[0]["previous_status"] == "submitted"
    assert history[0]["new_status"] == "reviewed"
    assert history[0]["actor_id"] == EMPLOYER
    notifications = graduate.get("/api/graduates/notifications").json()["notifications"]
    assert len(notifications) == 2
    assert client.get(f"/api/admin/listings/{listing_id}/export").status_code == 200
    with Session(engine) as session:
        assert session.get(Application, application_id).status == "reviewed"


def test_openapi_documents_csrf_header_and_role_constraints(client):
    schema = client.get("/openapi.json").json()
    login = schema["paths"]["/api/auth/login"]["post"]
    assert any(
        parameter["name"] == "x-csrf-token" and parameter["in"] == "header"
        for parameter in login["parameters"]
    )
    role = schema["components"]["schemas"]["RoleAssignment"]
    assert role["additionalProperties"] is False
    assert role["properties"]["role"]["enum"] == ["graduate", "employer"]


def test_saved_postman_requests_complete_cookie_and_csrf_login_flow(client):
    collection = json.loads(
        Path("postman/FastStarter.postman_collection.json").read_text(encoding="utf-8")
    )
    token = ""
    for item in collection["item"]:
        request = item["request"]
        path = request["url"]["raw"].replace("{{baseUrl}}", "")
        headers = {
            header["key"]: header["value"].replace("{{csrfToken}}", token)
            for header in request["header"]
        }
        kwargs = {}
        if "body" in request:
            kwargs["json"] = json.loads(request["body"]["raw"])
        response = client.request(request["method"], path, headers=headers, **kwargs)
        assert response.status_code == 200, item["name"]
        if isinstance(response.json(), dict):
            token = response.json().get("csrf_token", token)
    assert isinstance(response.json(), list)
    assert all(set(user) == {"id", "username", "email"} for user in response.json())
