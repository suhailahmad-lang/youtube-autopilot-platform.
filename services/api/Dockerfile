FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY services/api ./services/api
COPY scripts ./scripts
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir .

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /var/lib/youtube-autopilot/media \
    && chown -R appuser:appuser /var/lib/youtube-autopilot
USER appuser
ENV MEDIA_STORAGE_ROOT=/var/lib/youtube-autopilot/media
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
