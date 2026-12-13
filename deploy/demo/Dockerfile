# 공개 데모의 yomori 이미지. 서버(FastAPI)와 빌드한 화면(web/dist)만 담는다. 작업꾼과 Hermes는 없다.
# 빌드 맥락은 저장소 루트다(compose.yaml의 build.context). 데이터는 이미지에 넣지 않고 /data 볼륨으로 받는다.

FROM node:24-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY server/pyproject.toml server/alembic.ini server/
COPY server/yomori server/yomori
COPY server/alembic server/alembic
RUN pip install ./server
COPY --from=web /app/web/dist web/dist
RUN useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin yomori
USER yomori
# 서버는 tailscale 컨테이너와 함께 쓰는 네트워크의 127.0.0.1에만 연다. 읽기 전용이다
ENV YOMORI_HOST=127.0.0.1 \
    YOMORI_PORT=8710 \
    YOMORI_READ_ONLY=1 \
    YOMORI_DATA_DIR=/data \
    YOMORI_NOTES_DIR=/data/notes \
    YOMORI_WEB_DIR=/app/web/dist
WORKDIR /app/server
CMD ["python", "-m", "yomori"]
