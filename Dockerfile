# The image carries its own trained model: same commit, same data, same model.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-install-project
COPY src src
COPY data data
RUN uv sync --locked --no-editable
RUN .venv/bin/earthfall build && .venv/bin/earthfall evaluate && .venv/bin/earthfall train

FROM python:3.12-slim
RUN useradd --system --uid 10001 earthfall
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH EARTHFALL_HOME=/app
COPY --from=build --chown=earthfall /app/.venv .venv
COPY --from=build --chown=earthfall /app/data data
COPY --from=build --chown=earthfall /app/var var
COPY --chown=earthfall site site
USER earthfall
EXPOSE 8000
HEALTHCHECK CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health/live', timeout=3)"]
CMD ["earthfall", "serve", "--host", "0.0.0.0"]
