from app.core.config import Settings


def make_settings(**overrides) -> Settings:
    # _env_file=None stops the real .env from leaking into the test.
    return Settings(
        _env_file=None,
        database_url="postgresql+psycopg://u:p@localhost/db",
        jwt_secret_key="secret",
        **overrides,
    )


def test_defaults_are_sensible(monkeypatch):
    # The test suite sets ENVIRONMENT=test; remove it to see the real default.
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    settings = make_settings()

    assert settings.environment == "development"
    assert settings.redis_url.startswith("redis://")
    assert settings.storage_backend == "local"
    assert settings.chunk_overlap < settings.chunk_size


def test_cors_origins_are_split_and_trimmed():
    settings = make_settings(cors_origins="http://localhost:3000, https://app.example.com ,")

    assert settings.cors_origin_list == [
        "http://localhost:3000",
        "https://app.example.com",
    ]
