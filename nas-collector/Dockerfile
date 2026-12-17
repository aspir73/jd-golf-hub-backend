# NAS 수집기/중계 공용 이미지 (Synology DS225+ Container Manager, linux/amd64).
# 같은 이미지로 compose에서 relay / collector 두 서비스를 띄운다(docker-compose.yml 참고).
FROM python:3.12-slim

ARG TARGETARCH
ENV TZ=Asia/Seoul \
    PYTHONUNBUFFERED=1 \
    CLOUDFLARED_BIN=/usr/local/bin/cloudflared

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl tzdata \
    && curl -fsSL -o /usr/local/bin/cloudflared \
       "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${TARGETARCH:-amd64}" \
    && chmod +x /usr/local/bin/cloudflared \
    && apt-get purge -y curl && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY *.py ./
# config.json / logs 는 이미지에 넣지 않고 compose 볼륨으로 마운트한다(시크릿이 이미지에 남지 않게).

CMD ["python", "-I", "run_collectors.py"]
