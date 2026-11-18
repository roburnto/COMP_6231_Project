FROM python:3.13.7-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build

# The shared package is installed first, so this project's dependency on it is already met.
COPY common/pyproject.toml /common/pyproject.toml
COPY common/src /common/src
RUN pip install --no-cache-dir --root-user-action=ignore /common && rm -rf /common

COPY collector/pyproject.toml ./
COPY collector/src ./src

# Build this stage to run the tests: docker build -f collector/Dockerfile --target test .
FROM base AS test
COPY collector/tests ./tests
RUN pip install --no-cache-dir --root-user-action=ignore ".[test]" \
    && pytest

FROM base AS runtime
RUN pip install --no-cache-dir --root-user-action=ignore . \
    && rm -rf /build

WORKDIR /

# UID 1000 matches the first user on the team's Ubuntu VMs, for bind-mounted data.
RUN useradd --create-home --uid 1000 collector

USER collector
CMD ["bixi-collector"]
