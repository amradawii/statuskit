FROM python:3.10.1-slim-bullseye AS tailwind

WORKDIR /build

ARG TAILWIND_VERSION=v3.0.12
ARG TAILWIND_SHA256=b4da6c35914375fa2b9d63e261a4a6f09f98b745f0a672d70aca09aea8af2446

RUN python -c "import hashlib, os, urllib.request; \
    url = 'https://github.com/tailwindlabs/tailwindcss/releases/download/${TAILWIND_VERSION}/tailwindcss-linux-x64'; \
    data = urllib.request.urlopen(url).read(); \
    digest = hashlib.sha256(data).hexdigest(); \
    assert digest == '${TAILWIND_SHA256}', f'checksum mismatch: {digest}'; \
    open('/usr/local/bin/tailwindcss', 'wb').write(data); \
    os.chmod('/usr/local/bin/tailwindcss', 0o755)"

COPY tailwind.config.js ./
COPY static/css/input.css ./static/css/input.css
COPY . .

RUN mkdir -p static/css \
    && /usr/local/bin/tailwindcss -i static/css/input.css -o static/css/app.css --minify


FROM python:3.10.1-slim-bullseye AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY . .
COPY --from=tailwind /build/static/css/app.css ./static/css/app.css

RUN addgroup --system statuskit \
    && adduser --system --ingroup statuskit statuskit \
    && mkdir -p /app/staticfiles /app/media \
    && DJANGO_SETTINGS_MODULE=statuskit.settings.prod \
       SECRET_KEY=build-only-collectstatic \
       ALLOWED_HOSTS=localhost \
       python manage.py collectstatic --noinput \
    && chown -R statuskit:statuskit /app

USER statuskit

EXPOSE 8000

CMD ["gunicorn", "statuskit.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "-"]


FROM production AS dev

USER root

COPY requirements-dev.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements-dev.txt

COPY --from=tailwind /usr/local/bin/tailwindcss /usr/local/bin/tailwindcss

RUN chown -R statuskit:statuskit /app

USER statuskit
