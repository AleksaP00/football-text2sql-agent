# Stage 1 (builder): install the dependencies and our package into a virtual environment.
FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
# Use the image's own Python (the runtime stage has the same one) and compile .pyc for faster start
ENV UV_PYTHON_DOWNLOADS=0 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app

# Dependencies first: this layer is rebuilt only when pyproject.toml or uv.lock change
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

# Then our code, installed as a normal package (not editable), so prompts/*.md come along
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# Stage 2 (runtime): only Python and the finished environment, without uv or build files.
FROM python:3.12-slim
# A normal user without a shell, so a hacked process cannot do much inside the container
RUN useradd --system --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
# The demo page and its settings. The same image runs the API and the UI, with a different command
COPY ui ./ui
COPY .streamlit ./.streamlit
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000 8501

# slim has no curl, so the check uses Python; it fails (and so marks the container unhealthy)
# when /health does not answer with 200 (urlopen raises an error on 503)
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

CMD ["uvicorn", "text2sql.api:app", "--host", "0.0.0.0", "--port", "8000"]
