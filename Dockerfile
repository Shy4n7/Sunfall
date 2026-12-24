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
RUN .venv/bin/sunfall build && .venv/bin/sunfall evaluate && .venv/bin/sunfall train

FROM python:3.12-slim
RUN useradd --system --uid 10001 sunfall
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH SUNFALL_HOME=/app
COPY --from=build --chown=sunfall /app/.venv .venv
COPY --from=build --chown=sunfall /app/data data
COPY --from=build --chown=sunfall /app/var var
COPY --chown=sunfall site site
USER sunfall
EXPOSE 8000
HEALTHCHECK CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health/live', timeout=3)"]
CMD ["sunfall", "serve", "--host", "0.0.0.0"]
