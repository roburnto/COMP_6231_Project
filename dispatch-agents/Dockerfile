FROM python:3.13.7-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build

# The shared package is installed first, so this project's dependency on it is already met.
COPY common/pyproject.toml /common/pyproject.toml
COPY common/src /common/src
RUN pip install --no-cache-dir --root-user-action=ignore /common && rm -rf /common

COPY dispatch-agents/pyproject.toml ./
COPY dispatch-agents/src ./src

# Build this stage to run the tests: docker build -f dispatch-agents/Dockerfile --target test .
FROM base AS test
COPY dispatch-agents/tests ./tests
RUN pip install --no-cache-dir --root-user-action=ignore ".[test]" \
    && pytest

FROM base AS runtime
# Copying the tested source makes every runtime build run the test stage.
COPY --from=test /build /build
RUN pip install --no-cache-dir --root-user-action=ignore . \
    && rm -rf /build

WORKDIR /

# UID 1000 matches the first user on the team's Ubuntu VMs, for bind-mounted results.
RUN useradd --create-home --uid 1000 agent

USER agent
CMD ["bixi-dispatch-agent"]
