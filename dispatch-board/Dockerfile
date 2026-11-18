FROM python:3.13.7-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build
COPY pyproject.toml ./
COPY src ./src

# Build this stage to run the tests: docker build --target test dispatch-board
FROM base AS test
COPY tests ./tests
RUN pip install --no-cache-dir --root-user-action=ignore ".[test]" \
    && pytest

FROM base AS runtime
# Copying the tested source makes every runtime build run the test stage.
COPY --from=test /build /build
RUN pip install --no-cache-dir --root-user-action=ignore . \
    && rm -rf /build

WORKDIR /

# UID 1000 matches the first user on the team's Ubuntu VMs, for bind-mounted results.
RUN useradd --create-home --uid 1000 board

USER board
EXPOSE 8080
CMD ["bixi-dispatch-board"]
