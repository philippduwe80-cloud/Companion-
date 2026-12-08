# Companion-Image für Entwicklung, CI und später den Tower (x86_64/arm64).
# Enthält keine Sensortreiber; ROS 2 folgt in einem eigenen Image (siehe docs/DECISIONS.md).
# Companion hat zur Laufzeit keine Fremdabhängigkeiten, daher kein pip install nötig.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    COMPANION_HOME=/app

WORKDIR /app
RUN useradd --create-home --uid 1000 companion \
    && mkdir -p /app/logs /app/runtime /app/data \
    && chown -R companion /app
COPY src ./src
COPY config ./config

USER companion
ENTRYPOINT ["python", "-m", "companion"]
CMD ["--config", "/app/config/docker.toml", "run"]
