FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        default-libmysqlclient-dev \
        pkg-config \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends libmariadb3 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system django \
    && useradd --system --gid django --home-dir /app django

WORKDIR /app
COPY --from=builder /install /usr/local
COPY --chown=django:django . .

RUN mkdir -p /app/media /app/staticfiles /app/.gunicorn \
    && chown -R django:django /app/media /app/staticfiles /app/.gunicorn
USER django

RUN python manage.py collectstatic --noinput

EXPOSE 8000

CMD ["gunicorn", "gym_project.wsgi:application", "--bind", "0.0.0.0:8000"]
