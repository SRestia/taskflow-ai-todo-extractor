import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

AUTH = "/api/v1/auth"
PASSWORD = "Local-test-River!2026"


@pytest.fixture(autouse=True)
def clear_auth_throttle():
    cache.clear()
    yield
    cache.clear()


def csrf(client):
    response = client.get(f"{AUTH}/session/")
    assert response.status_code == 200
    return {"HTTP_X_CSRFTOKEN": response.json()["csrf_token"]}


def test_anonymous_session_does_not_expose_business_data(db):
    response = APIClient().get(f"{AUTH}/session/")
    assert response.json()["user"] is None
    assert response.json()["csrf_token"]
    assert response["Cache-Control"] == "private, no-store"
    assert APIClient().get("/api/health/").status_code == 200


def test_registration_hashes_password_and_logs_in(db, django_user_model, settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]
    client = APIClient(enforce_csrf_checks=True)
    headers = csrf(client)
    response = client.post(f"{AUTH}/register/", {
        "username": "alice", "password": PASSWORD, "password_confirm": PASSWORD,
        "is_staff": True, "is_superuser": True,
    }, format="json", **headers)
    assert response.status_code == 201
    user = django_user_model.objects.get(username="alice")
    assert user.check_password(PASSWORD)
    assert not user.is_staff and not user.is_superuser
    assert user.password.startswith("pbkdf2_sha256$")
    assert "password" not in response.json()["user"]
    assert client.cookies["sessionid"]["httponly"]
    assert client.get(f"{AUTH}/session/").json()["user"]["id"] == user.id
    assert client.get("/api/v1/tasks/").json() == []
    assert client.get("/api/v1/preferences/protected-time/").json() == []


@pytest.mark.parametrize("payload", [
    {"username": "alice", "password": "123", "password_confirm": "123"},
    {"username": "alice", "password": PASSWORD, "password_confirm": "different"},
    {"username": "invalid user!", "password": PASSWORD, "password_confirm": PASSWORD},
])
def test_registration_rejects_invalid_input(db, payload, django_user_model):
    client = APIClient(enforce_csrf_checks=True)
    assert client.post(f"{AUTH}/register/", payload, format="json", **csrf(client)).status_code == 400
    assert not django_user_model.objects.exists()


def test_registration_rejects_duplicate_username(db, django_user_model):
    django_user_model.objects.create_user(username="alice", password=PASSWORD)
    client = APIClient(enforce_csrf_checks=True)
    response = client.post(f"{AUTH}/register/", {
        "username": "alice", "password": PASSWORD, "password_confirm": PASSWORD,
    }, format="json", **csrf(client))
    assert response.status_code == 400
    assert django_user_model.objects.count() == 1


@pytest.mark.parametrize("endpoint", ["login", "register"])
def test_anonymous_auth_writes_require_csrf(db, endpoint):
    response = APIClient(enforce_csrf_checks=True).post(f"{AUTH}/{endpoint}/", {
        "username": "alice", "password": PASSWORD, "password_confirm": PASSWORD,
    }, format="json")
    assert response.status_code == 403


def test_login_origin_is_validated(db, django_user_model):
    django_user_model.objects.create_user(username="alice", password=PASSWORD)
    client = APIClient(enforce_csrf_checks=True)
    response = client.post(f"{AUTH}/login/", {"username": "alice", "password": PASSWORD},
        format="json", HTTP_ORIGIN="https://untrusted.example", **csrf(client))
    assert response.status_code == 403


def test_login_logout_invalidates_server_session(db, django_user_model):
    user = django_user_model.objects.create_user(username="alice", password=PASSWORD)
    client = APIClient(enforce_csrf_checks=True)
    response = client.post(f"{AUTH}/login/", {"username": user.username, "password": PASSWORD}, format="json", **csrf(client))
    assert response.status_code == 200
    old_cookie = client.cookies["sessionid"].value
    assert client.get("/api/v1/tasks/").status_code == 200
    assert client.post(f"{AUTH}/logout/", {}, format="json").status_code == 403
    assert client.post(f"{AUTH}/logout/", {}, format="json", HTTP_X_CSRFTOKEN=response.json()["csrf_token"]).status_code == 200
    assert client.get("/api/v1/tasks/").status_code == 401
    replay = APIClient()
    replay.cookies["sessionid"] = old_cookie
    assert replay.get("/api/v1/tasks/").status_code == 401


def test_switching_login_rotates_session_and_changes_identity(db, django_user_model):
    first = django_user_model.objects.create_user(username="alice", password=PASSWORD)
    second = django_user_model.objects.create_user(username="bob", password=PASSWORD)
    client = APIClient(enforce_csrf_checks=True)
    client.post(f"{AUTH}/login/", {"username": first.username, "password": PASSWORD}, format="json", **csrf(client))
    old_cookie = client.cookies["sessionid"].value
    response = client.post(f"{AUTH}/login/", {"username": second.username, "password": PASSWORD}, format="json", **csrf(client))
    assert response.status_code == 200
    assert response.json()["user"]["id"] == second.id
    assert client.cookies["sessionid"].value != old_cookie
    replay = APIClient()
    replay.cookies["sessionid"] = old_cookie
    assert replay.get("/api/v1/tasks/").status_code == 401


def test_authenticated_business_writes_require_csrf(db, django_user_model):
    user = django_user_model.objects.create_user(username="alice", password=PASSWORD)
    client = APIClient(enforce_csrf_checks=True)
    logged_in = client.post(f"{AUTH}/login/", {"username": user.username, "password": PASSWORD}, format="json", **csrf(client))
    assert client.post("/api/v1/tasks/", {"title": "Report"}, format="json").status_code == 403
    created = client.post("/api/v1/tasks/", {"title": "Report"}, format="json", HTTP_X_CSRFTOKEN=logged_in.json()["csrf_token"])
    assert created.status_code == 201
    assert created["Cache-Control"] == "private, no-store"


def test_wrong_password_and_inactive_users_cannot_sign_in(db, django_user_model):
    django_user_model.objects.create_user(username="inactive", password=PASSWORD, is_active=False)
    client = APIClient(enforce_csrf_checks=True)
    for name in ["missing", "inactive"]:
        response = client.post(f"{AUTH}/login/", {"username": name, "password": PASSWORD}, format="json", **csrf(client))
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid username or password."
    assert client.get(f"{AUTH}/session/").json()["user"] is None


def test_login_attempts_are_throttled(db):
    client = APIClient(enforce_csrf_checks=True)
    headers = csrf(client)
    for _ in range(20):
        assert client.post(f"{AUTH}/login/", {"username": "missing", "password": PASSWORD}, format="json", **headers).status_code == 401
    assert client.post(f"{AUTH}/login/", {"username": "missing", "password": PASSWORD}, format="json", **headers).status_code == 429
