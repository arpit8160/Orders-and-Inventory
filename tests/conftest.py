"""
Test setup.

Tests run against a SEPARATE database (default: workshop_registration_test)
on the same MongoDB server as MONGODB_URL. That database is wiped before
and after the test run, so never point it at real data.
"""

import itertools
import os
from datetime import datetime, timedelta, timezone

# Must be set before the app (and its settings) are imported
os.environ["DATABASE_NAME"] = os.environ.get(
    "TEST_DATABASE_NAME", "workshop_registration_test"
)

if not os.environ["DATABASE_NAME"].endswith("_test"):
    raise RuntimeError("Test database name must end with '_test'")

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.database import (  # noqa: E402
    client as mongo_client,
    close_database,
    connect_database,
    create_indexes,
    database
)
from app.main import app  # noqa: E402


PASSWORD = "password123"

_counter = itertools.count()


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
async def api():

    await connect_database()
    await mongo_client.drop_database(database.name)
    await create_indexes()

    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        timeout=60
    ) as client:
        yield client

    await mongo_client.drop_database(database.name)
    await close_database()


@pytest.fixture(autouse=True)
async def clean_database(api):

    for name in (
        "users",
        "registrations",
        "waiting_list",
        "workshops",
        # old per-status collections; cleaned in case of old data
        "upcoming_workshops",
        "current_workshops",
        "end_workshops",
        "past_workshops"
    ):
        await database[name].delete_many({})

    yield


@pytest.fixture
def make_user(api):

    async def _make_user(role: str = "user") -> dict:

        n = next(_counter)
        email = f"{role}{n}@gmail.com"

        response = await api.post("/api/auth/register", json={
            "name": f"Test {role.title()} {n}",
            "email": email,
            "password": PASSWORD
        })
        assert response.status_code == 201, response.text
        user = response.json()

        if role != "user":
            await database.users.update_one(
                {"email": email}, {"$set": {"role": role}}
            )

        response = await api.post("/api/auth/login", json={
            "email": email,
            "password": PASSWORD
        })
        assert response.status_code == 200, response.text
        token = response.json()["access_token"]

        return {
            **user,
            "headers": {"Authorization": f"Bearer {token}"}
        }

    return _make_user


@pytest.fixture
def make_workshop(api, make_user):

    async def _make_workshop(
        capacity: int = 2,
        start: datetime | None = None,
        hours: int = 2,
        registration_deadline: datetime | None = None,
        staff: dict | None = None
    ) -> dict:

        staff = staff or await make_user("staff")
        start = start or datetime.now(timezone.utc) + timedelta(days=1)

        body = {
            "title": f"Workshop {next(_counter)}",
            "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=hours)).isoformat(),
            "Total_capacity_of_student": capacity
        }

        if registration_deadline:
            body["registration_deadline"] = registration_deadline.isoformat()

        response = await api.post(
            "/api/workshops/create", json=body, headers=staff["headers"]
        )
        assert response.status_code == 201, response.text

        return response.json()

    return _make_workshop
