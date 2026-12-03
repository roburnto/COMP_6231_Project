FROM python:3.13.7-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build

# The shared package is installed first, so this project's dependency on it is already met.
COPY common/pyproject.toml /common/pyproject.toml
COPY common/src /common/src
RUN pip install --no-cache-dir --root-user-action=ignore /common && rm -rf /common

COPY dispatch-board/pyproject.toml ./
COPY dispatch-board/src ./src

# Build this stage to run the tests: docker build -f dispatch-board/Dockerfile --target test .
FROM base AS test
COPY dispatch-board/tests ./tests
RUN pip install --no-cache-dir --root-user-action=ignore ".[test]" \
    && pytest

FROM base AS runtime
# Copying the tested source makes every runtime build run the test stage.
COPY --from=test /build /build
RUN pip install --no-cache-dir --root-user-action=ignore . \
    && rm -rf /build

WORKDIR /

# The street map, if dispatch-board/basemap/fetch.sh was run before the build. The script is
# copied too, so the folder always exists. Without the map the page shows stations only.
COPY dispatch-board/basemap/ /opt/basemap/

# UID 1000 matches the first user on the team's Ubuntu VMs, for bind-mounted results.
RUN useradd --create-home --uid 1000 board

USER board
EXPOSE 8080
CMD ["bixi-dispatch-board"]
