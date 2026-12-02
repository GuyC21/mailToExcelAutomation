FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data/inbox /app/data/regression_suite && \
    adduser --disabled-password --gecos "" appuser && \
    chown -R appuser:appuser /app && \
    if [ -d /app/seed_data ]; then chmod -R a-w /app/seed_data; fi
USER appuser

EXPOSE 8000
# Single worker required (in-process Excel lock + RateLimiter); binds Render's $PORT without --reload
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
