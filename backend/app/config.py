from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "CYB-POC Grievance Agent"
    app_secret_key: str = "change-me-to-a-long-random-secret"
    app_cors_origins: str = "http://localhost:3000,http://localhost:3001"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    database_url: str = "sqlite+aiosqlite:///./data/cyb_poc.db"
    redis_url: str = ""

    auth_mode: str = "local_jwt"
    keycloak_url: str = ""
    keycloak_realm: str = "cyb-poc"
    keycloak_client_id: str = "cyb-poc-api"
    keycloak_client_secret: str = ""

    llm_provider: str = "ollama"
    llm_base_url: str = ""
    llm_model: str = "qwen2.5vl:7b"
    llm_api_key: str = "ollama"
    ollama_host: str = ""
    ollama_model: str = ""
    llm_timeout_seconds: float = 90.0

    asr_provider: str = "faster_whisper"
    tts_provider: str = "sapi"
    lid_provider: str = "heuristic"
    translation_provider: str = "passthrough"

    s3_endpoint: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket: str = "cyb-poc-evidence"
    local_storage_dir: str = "./data/storage"

    log_level: str = "INFO"
    service_token: str = "change-me-service-token"
    login_rate_limit: int = 20
    api_rate_limit: int = 180

    livekit_url: str = "ws://127.0.0.1:7880"
    livekit_api_key: str = "devkey"
    livekit_api_secret: str = "secret"
    livekit_sip_trunk_id: str = ""
    poc_test_sip_number: str = ""

    seed_admin_username: str = "admin"
    seed_admin_password: str = "ChangeMe!Admin123"
    seed_officer_username: str = "officer"
    seed_officer_password: str = "ChangeMe!Officer123"

    jwt_expire_minutes: int = 480

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.app_cors_origins.split(",") if o.strip()]

    @property
    def openai_compat_base_url(self) -> str:
        raw = (self.llm_base_url or self.ollama_host or "").rstrip("/")
        if not raw:
            return ""
        if raw.endswith("/v1"):
            return raw
        return raw + "/v1"

    @property
    def resolved_llm_model(self) -> str:
        return self.ollama_model or self.llm_model

    @property
    def llm_configured(self) -> bool:
        return bool(self.openai_compat_base_url)

    @property
    def resolved_database_url(self) -> str:
        url = self.database_url
        prefix = "sqlite+aiosqlite:///"
        if url.startswith(prefix) and not url.startswith(prefix + "/") and "://" in url:
            rel = url[len(prefix) :]
            if rel.startswith("./"):
                abs_path = (ROOT / rel[2:]).resolve()
                abs_path.parent.mkdir(parents=True, exist_ok=True)
                return prefix + abs_path.as_posix()
        return url

    @property
    def resolved_storage_dir(self) -> Path:
        p = Path(self.local_storage_dir)
        if not p.is_absolute():
            p = ROOT / p
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
