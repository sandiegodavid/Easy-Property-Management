# Local containerized hosting test image (Admin + Operator only).
# Not for production use; production builds use Dockerfile.admin and Dockerfile.operator.
FROM node:22-slim AS web-builder

WORKDIR /build

COPY package.json package-lock.json tsconfig.base.json tsconfig.json ./
COPY apps/web/package.json apps/web/package.json
COPY packages/contracts/package.json packages/contracts/package.json
COPY packages/ui/package.json packages/ui/package.json
RUN npm ci --no-audit --no-fund

COPY packages packages
COPY apps/web/index.html apps/web/vite.config.ts apps/web/vite.admin.config.ts apps/web/
COPY apps/web/admin apps/web/admin
COPY apps/web/src apps/web/src
RUN npm run build --workspace @epm/web && npm run build:admin

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    EPM_APPLICATION_DIR=/opt/epm/app \
    EPM_DATA_DIR=/data \
    PYTHONPATH=/opt/epm/app/apps/server:/opt/epm/local-test

WORKDIR /opt/epm/app

COPY pyproject.toml /opt/epm/app/pyproject.toml
RUN python -m venv /opt/epm/venv \
    && python -c "import tomllib; p=tomllib.loads(open('pyproject.toml').read())['project']; print('\n'.join([*p['dependencies'], *p['optional-dependencies']['dev']]))" > /tmp/requirements.txt \
    && /opt/epm/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

COPY alembic.ini /opt/epm/app/alembic.ini
COPY database /opt/epm/app/database
COPY demo /opt/epm/app/demo
COPY apps/server/app /opt/epm/app/apps/server/app
COPY --from=web-builder /build/apps/web/dist /opt/epm/app/apps/web/dist
COPY --from=web-builder /build/apps/server/app/admin_build/dist /opt/epm/app/apps/server/app/admin_build/dist
COPY deploy/hosted-mvp/local-test /opt/epm/local-test

RUN mkdir -p /data /inventory /channel /workspace /control /scratch /probe /routes /recovery /sender /public /mail /inbox /mail-channel /fixture-status /assigned-status && chown -R 65532:65532 /data /inventory /channel /workspace /control /scratch /probe /routes /recovery /sender /public /mail /inbox /mail-channel /fixture-status /assigned-status

USER 65532:65532
EXPOSE 8000 8081
