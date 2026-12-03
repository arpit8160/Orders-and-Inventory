
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):

    MONGODB_URL: str
    DATABASE_NAME: str
    SECRET_KEY: str

    # Staff account created/updated on startup (optional)
    STAFF_EMAIL: str | None = None
    STAFF_PASSWORD: str | None = None
    STAFF_NAME: str = "Admin"

    # Admin account created/updated on startup (optional).
    # Admin can see all data and create staff and user accounts.
    ADMIN_EMAIL: str | None = None
    ADMIN_PASSWORD: str | None = None
    ADMIN_NAME: str = "Super Admin"

    # Times typed without a timezone are read in this zone,
    # and workshop times are shown in it
    APP_TIMEZONE: str = "Asia/Kolkata"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8"
    )


settings = Settings()
