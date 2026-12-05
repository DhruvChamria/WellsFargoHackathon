FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONPATH=/app/code/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RR_STATE_DIR=/var/lib/recoverready \
    RR_REQUIRE_RESTIC=1
# restic comes from the Debian package repository (apt), never a curl/GitHub binary download.
# The app and test suite are written to degrade gracefully if this is absent at runtime; this
# image happens to guarantee it, and RR_REQUIRE_RESTIC=1 turns a missing binary into a build-time
# test failure here so we would notice if the apt install ever silently stopped working.
RUN apt-get update \
    && apt-get install -y --no-install-recommends restic \
    && rm -rf /var/lib/apt/lists/*
COPY code/requirements.txt code/constraints.txt /app/code/
RUN restic version \
    && python -m pip install --no-cache-dir -r /app/code/requirements.txt \
    && python -m pip check \
    && groupadd --gid 10001 recoverready \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /var/lib/recoverready recoverready \
    && install -d -m 700 -o 10001 -g 10001 /var/lib/recoverready
COPY pytest.ini /app/pytest.ini
COPY code /app/code
COPY ["docs/Data and FAQs/data.zip", "/app/docs/Data and FAQs/data.zip"]
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=20s --timeout=3s --start-period=10s \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8080/health', timeout=2).close()"]
CMD ["python", "-m", "uvicorn", "recoverready.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
