FROM python:3.13.7-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build

# The shared package is installed first, so this project's dependency on it is already met.
COPY common/pyproject.toml /common/pyproject.toml
COPY common/src /common/src
RUN pip install --no-cache-dir --root-user-action=ignore /common && rm -rf /common

COPY node-control/pyproject.toml ./
COPY node-control/src ./src

# Build this stage to run the tests: docker build -f node-control/Dockerfile --target test .
FROM base AS test
COPY node-control/tests ./tests
RUN pip install --no-cache-dir --root-user-action=ignore ".[test]" \
    && pytest

FROM base AS runtime
# Copying the tested source makes every runtime build run the test stage.
COPY --from=test /build /build
RUN pip install --no-cache-dir --root-user-action=ignore . \
    && rm -rf /build

WORKDIR /

# It talks to the Docker socket, which only root can open on most hosts. Its only power is the
# fixed action list in NodeController, on this node's own containers.
EXPOSE 8095
CMD ["bixi-node-control"]
