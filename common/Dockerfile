FROM python:3.13.7-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build
COPY common/pyproject.toml ./
COPY common/src ./src

# Build this stage to run the tests: docker build -f common/Dockerfile --target test .
FROM base AS test
COPY common/tests ./tests
RUN pip install --no-cache-dir --root-user-action=ignore ".[test]" \
    && pytest
