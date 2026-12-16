# syntax=docker/dockerfile:1
# PyMuPDF 2.2 requires onnxruntime, which lacks a CPython 3.15 Linux amd64 wheel.
FROM python:3.13-slim-trixie AS base
RUN apt-get update && apt-get install -y --no-install-recommends libseccomp2 \
    && rm -rf /var/lib/apt/lists/*

FROM base AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
WORKDIR /build
COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --only-binary=:all: -r requirements.txt \
    && /opt/venv/bin/pip check

# Les tests bloquent le build si les versions épinglées ne sont pas compatibles.
COPY app.py engine.py worker.py sandbox.py index.html style.css app.js gunicorn.conf.py test_api.py test_formatting.py ./
USER 10001:10001
RUN /opt/venv/bin/python -B -m unittest -v \
    && PUBLIC_ORIGIN=https://pdf.example.org /opt/venv/bin/gunicorn --check-config --config gunicorn.conf.py app:app

FROM base
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp TMPDIR=/tmp
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY app.py engine.py worker.py sandbox.py index.html style.css app.js gunicorn.conf.py ./
RUN chmod -R a-w /app /opt/venv
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s --retries=3 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz',timeout=3).close()"]
STOPSIGNAL SIGTERM
CMD ["gunicorn", "--config", "gunicorn.conf.py", "app:app"]
