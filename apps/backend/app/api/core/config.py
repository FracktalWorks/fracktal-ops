from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    SUPABASE_URL: str = ""
    SUPABASE_KEY: str = ""
    DATABASE_URL: str = ""
    DIRECT_URL: str = ""
    # Object storage provider: local | supabase | gcs. Empty = legacy auto
    # (supabase if SUPABASE_URL+SUPABASE_KEY are set, else local disk).
    STORAGE_BACKEND: str = ""
    GCS_BUCKET: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()
