from collections.abc import Mapping
from dataclasses import dataclass


class BadSettings(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Settings:
    database_url: str
    ai_api_key: str | None  # only jobs that never ask the AI work without it
    ai_model: str
    max_workers: int

    @classmethod
    def read(cls, environment: Mapping[str, str]) -> Settings:
        if not (url := environment.get("DATABASE_URL", "")).startswith("postgresql://"):
            raise BadSettings("DATABASE_URL must be set, like postgresql://user:password@host/where_to_eat")
        workers = environment.get("MAX_WORKERS", "10")
        if not workers.isdecimal() or int(workers) < 1:
            raise BadSettings(f"MAX_WORKERS must be a whole number from 1, not {workers!r}")
        return cls(
            database_url=url,
            ai_api_key=environment.get("AI_API_KEY") or None,
            ai_model=environment.get("AI_MODEL", "mistralai/mistral-5-flash"),
            max_workers=int(workers),
        )
