from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str
    redis_url: str
    jwt_secret: SecretStr = Field(min_length=32)
    cors_origins: str = "http://localhost:8081,http://127.0.0.1:8081"

    @property
    def allowed_origins(self) -> list[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]

    opendota_url: str = "https://api.opendota.com/api/"
    access_minutes: int = Field(default=15, gt=0)
    session_days: int = Field(default=30, gt=0)


settings = Settings()
