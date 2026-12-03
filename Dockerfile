FROM python:3.12-slim
WORKDIR /srv

COPY pyproject.toml ./
COPY app app
RUN pip install --no-cache-dir .

COPY migrations migrations
COPY alembic.ini .

CMD ["/bin/sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8020"]
