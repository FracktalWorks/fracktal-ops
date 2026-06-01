from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    SUPABASE_URL: str = ""
    SUPABASE_KEY: str = ""
    DATABASE_URL: str = ""
    DIRECT_URL: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()
