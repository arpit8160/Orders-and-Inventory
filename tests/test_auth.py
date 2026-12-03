import pytest
from tests.conftest import PASSWORD


pytestmark = pytest.mark.anyio


async def test_register_returns_profile_without_password(api):
    response = await api.post("/api/auth/register", json={
        "name": "Alice", "email": "Alice@Gmail.com", "password": PASSWORD
    })

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "alice@gmail.com"
    assert body["role"] == "user"
    assert "password" not in body


async def test_duplicate_email_rejected(api, make_user):
    user = await make_user()

    response = await api.post("/api/auth/register", json={
        "name": "Again", "email": user["email"].upper(), "password": PASSWORD
    })

    assert response.status_code == 400


async def test_short_password_rejected(api):
    response = await api.post("/api/auth/register", json={
        "name": "Bob", "email": "bob@gmail.com", "password": "short"
    })

    assert response.status_code == 422


async def test_login_wrong_password(api, make_user):
    user = await make_user()

    response = await api.post("/api/auth/login", json={
        "email": user["email"], "password": "wrong-password"
    })

    assert response.status_code == 401


async def test_login_unknown_email(api):
    response = await api.post("/api/auth/login", json={
        "email": "nobody@gmail.com", "password": PASSWORD
    })

    assert response.status_code == 401


async def test_me_returns_current_user(api, make_user):
    user = await make_user()

    response = await api.get("/api/auth/me", headers=user["headers"])

    assert response.status_code == 200
    assert response.json()["id"] == user["id"]


async def test_login_returns_only_the_token(api, make_user):
    user = await make_user()

    response = await api.post("/api/auth/login", json={
        "email": user["email"], "password": PASSWORD
    })

    assert response.status_code == 200
    assert set(response.json()) == {"access_token"}


async def test_token_carries_no_user_details(api, make_user):
    import jwt

    user = await make_user()
    token = user["headers"]["Authorization"].removeprefix("Bearer ")

    payload = jwt.decode(token, options={"verify_signature": False})

    assert set(payload) == {"sub", "exp", "iat"}
    assert payload["sub"] == user["id"]
    assert user["email"] not in token


async def test_role_still_enforced_without_role_in_token(api, make_user):
    """Permissions come from the database, so a role change applies at once."""
    from app.database import database

    user = await make_user()
    await database.users.update_one(
        {"email": user["email"]}, {"$set": {"role": "staff"}}
    )

    response = await api.get("/api/auth/me", headers=user["headers"])

    assert response.json()["role"] == "staff"


# ==================================
# Only @gmail.com addresses
# ==================================

NOT_GMAIL = [
    "person@yahoo.com",
    "person@example.com",
    "person@gmail.co",
    "person@mail.gmail.com.evil.com",
]


@pytest.mark.parametrize("email", NOT_GMAIL)
async def test_register_needs_gmail(api, email):
    from app.database import database

    response = await api.post("/api/auth/register", json={
        "name": "Not Gmail", "email": email, "password": "password123"
    })

    assert response.status_code == 422
    assert "Email is not correct" in response.text
    assert await database.users.count_documents({"email": email}) == 0


@pytest.mark.parametrize("email", NOT_GMAIL)
async def test_login_needs_gmail(api, email):
    response = await api.post("/api/auth/login", json={
        "email": email, "password": "password123"
    })

    assert response.status_code == 422
    assert "Email is not correct" in response.text


async def test_gmail_in_capitals_is_accepted(api):
    response = await api.post("/api/auth/register", json={
        "name": "Caps", "email": "Caps.Person@GMAIL.COM", "password": "password123"
    })

    assert response.status_code == 201, response.text
    assert response.json()["email"] == "caps.person@gmail.com"

    login = await api.post("/api/auth/login", json={
        "email": "caps.person@gmail.com", "password": "password123"
    })
    assert login.status_code == 200


async def test_register_staff_needs_gmail(api, make_user):
    admin = await make_user("admin")

    response = await api.post("/api/auth/register_staff", json={
        "name": "Staff", "email": "staff@yahoo.com", "password": "password123"
    }, headers=admin["headers"])

    assert response.status_code == 422
