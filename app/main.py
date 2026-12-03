
import asyncio
import logging
from contextlib import asynccontextmanager
from app.routers import workshops
from fastapi import FastAPI

from app.database import (
    connect_database,
    create_indexes,
    close_database
)

from app.routers import auth
from app.routers import registrations
from app.routers import user_activity
from app.services.auth_service import (
    ensure_admin_account,
    ensure_staff_account
)
from app.services.registration_service import (
    migrate_waitlisted_registrations
)
from app.services.workshop_service import (
    migrate_old_workshop_collections,
    run_sync_forever
)



# Show INFO logs (including NOTIFY lines) in the server console
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)


@asynccontextmanager
async def lifespan(app: FastAPI):

    print("Connecting to MongoDB Atlas...")

    await connect_database()

    await create_indexes()

    print("MongoDB Atlas connected!")
    print("Indexes created successfully!")

    await ensure_staff_account()
    await ensure_admin_account()
    await migrate_old_workshop_collections()
    await migrate_waitlisted_registrations()
    sync_task = asyncio.create_task(run_sync_forever())

    yield

    sync_task.cancel()

    await close_database()

    print("Database connection closed!")


app = FastAPI(
    title="Workshop Registration API",
    description="Workshop management system",
    version="1.0.0",
    lifespan=lifespan
)

@app.get("/", tags=["Home Page"])

async def home():
    """
        home page of the API. start here. \n
        Returns a welcome message.
    """

    return {
        "message": "Welcome to Workshop ",
    }



app.include_router(auth.router)
app.include_router(workshops.router)
app.include_router(registrations.router)
app.include_router(user_activity.router)



