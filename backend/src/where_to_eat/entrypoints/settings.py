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
        def number(name: str, default: int) -> int:
            text = environment.get(name, str(default))
            if not text.isdecimal() or int(text) < 1:
                raise BadSettings(f"{name} must be a whole number from 1, not {text!r}")
            return int(text)

        if not (url := environment.get("DATABASE_URL", "")).startswith("postgresql://"):
            raise BadSettings("DATABASE_URL must be set, like postgresql://user:password@host/where_to_eat")
        return cls(
            database_url=url,
            ai_api_key=environment.get("AI_API_KEY") or None,
            ai_model=environment.get("AI_MODEL", "mistralai/mistral-5-flash"),
            max_workers=number("MAX_WORKERS", 10),
        )
