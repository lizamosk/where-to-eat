FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS base

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /bin/
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --extra overture --no-install-project
COPY src src
RUN uv sync --locked --no-dev --extra overture --no-editable

FROM base
WORKDIR /app
# yoyo writes down who migrates, and a user ID alone has no name
ENV PATH=/app/.venv/bin:$PATH LOGNAME=where-to-eat
COPY --from=build /app/.venv .venv
COPY migrations migrations
USER 1000:1000
EXPOSE 5001
CMD ["uvicorn", "--factory", "where_to_eat.entrypoints.http:serve", "--host", "0.0.0.0", "--port", "5001"]
