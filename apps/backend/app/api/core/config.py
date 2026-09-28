from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    DATABASE_URL: str = ""
    DIRECT_URL: str = ""
    # Object storage provider: local | gcs. Empty = local disk (dev/tests);
    # production sets gcs + GCS_BUCKET.
    STORAGE_BACKEND: str = ""
    GCS_BUCKET: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()
