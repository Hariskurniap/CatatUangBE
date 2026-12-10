from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://catatuang:catatuang@localhost:5432/catatuang"
    # true = jalankan migrasi Alembic (upgrade head) otomatis setiap server start
    auto_migrate: bool = True
    google_client_ids: str = ""
    jwt_secret: str = "change-me"
    jwt_expire_days: int = 30
    cors_origins: str = "http://localhost:5173,http://localhost,capacitor://localhost,https://localhost"
    # Development: izinkan frontend dari localhost / 127.0.0.1 / IP jaringan lokal di port berapa pun
    # (Vite pindah ke 5174, 5175, … bila 5173 sedang dipakai). Kosongkan di produksi.
    cors_origin_regex: str = (
        r"^https?://(localhost|127\.0\.0\.1|\[::1\]|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})(:\d+)?$"
    )

    @property
    def google_audiences(self) -> list[str]:
        return [c.strip() for c in self.google_client_ids.split(",") if c.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
