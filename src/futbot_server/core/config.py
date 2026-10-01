from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    project_name: str = "FutBot API"
    environment: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    database_url: str = "postgresql+asyncpg://futbot:futbot_dev_password@db:5432/futbot_db"
    redis_url: str = "redis://redis:6379/0"

    jwt_secret_key: str = "cambiar_por_un_secreto_seguro_en_produccion"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440

    s3_endpoint_url: str = "http://minio:9000"
    s3_access_key: str = "futbot_minio_user"
    s3_secret_key: str = "futbot_minio_password"
    s3_bucket_name: str = "futbot-uploads"
    s3_public_url_base: str = "http://localhost:9000/futbot-uploads"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
