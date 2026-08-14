FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SAFELOOP_PUBLIC_DEMO=1 \
    SAFELOOP_DATA_DIR=/tmp/safeloop

WORKDIR /app

RUN groupadd --system safeloop \
    && useradd --system --gid safeloop --no-create-home safeloop

COPY pyproject.toml README.md ./
COPY src ./src

RUN python -m pip install --no-cache-dir .

USER safeloop
EXPOSE 8000

CMD ["python", "-m", "uvicorn", "safeloop.web:build_default_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
