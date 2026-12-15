# The factory image a miner commits. Build for linux/amd64, the only platform the executor runs.
# For a release, pin both base images by digest (docker buildx imagetools inspect <image>).
ARG PYTHON_IMAGE=docker.io/library/python:3.14-slim-trixie
ARG NODE_IMAGE=docker.io/library/node:24-bookworm-slim

FROM ${NODE_IMAGE} AS node

FROM ${PYTHON_IMAGE}
# The same runtimes the judge's sandbox has, so what the factory tests is what the judge runs:
# Python 3.14, Node.js 24 with npm and, with WITH_BROWSER=1, headless Chromium with Playwright.
ARG WITH_BROWSER=1
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm

ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY requirements.lock requirements-browser.lock /opt/factory/
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && if [ "$WITH_BROWSER" = "1" ]; then \
         pip install --no-cache-dir --root-user-action=ignore --require-hashes -r /opt/factory/requirements-browser.lock \
         && python -m playwright install --with-deps --only-shell chromium; \
       else \
         pip install --no-cache-dir --root-user-action=ignore --require-hashes -r /opt/factory/requirements.lock; \
       fi \
    && rm -rf /var/lib/apt/lists/*

COPY src/fhfactory /opt/factory/fhfactory
COPY --chmod=0555 docker/factory-horde-factory /usr/local/bin/factory-horde-factory

# The root filesystem is read-only at run time and /tmp is the only writable place.
# No credential is set here or anywhere in the image: the executor supplies ANTHROPIC_BASE_URL and a
# placeholder CLAUDE_CODE_OAUTH_TOKEN, and its proxy holds the real key.
ENV PYTHONPATH=/opt/factory \
    HOME=/tmp/home \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
LABEL org.opencontainers.image.description="FactoryHorde software factory: multi-agent build, test, repair and review"
ENTRYPOINT ["/usr/local/bin/factory-horde-factory"]
