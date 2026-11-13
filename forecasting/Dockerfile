# Starts from the worker image so the driver matches every Ray worker exactly.
FROM comp6231-bixi/ray-node:0.1 AS base

USER root
WORKDIR /build
COPY pyproject.toml ./
COPY src ./src

# Build this stage to run the tests: docker build --target test forecasting
FROM base AS test
COPY tests ./tests
RUN pip install --no-cache-dir --root-user-action=ignore ".[test]" \
    && pytest

FROM base AS runtime
# Copying the tested source makes every runtime build run the test stage.
COPY --from=test /build /build
RUN pip install --no-cache-dir --root-user-action=ignore . \
    && rm -rf /build

WORKDIR /home/ray
USER ray
