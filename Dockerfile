# Tellynest: Python + a pinned static ffmpeg/ffprobe with NVENC.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

# An end-of-month build: the daily ones are deleted after two weeks, and then this file would stop building.
ARG FFMPEG=https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/ffmpeg-n8.1.3-1018-g945159fc5b
ARG TARGETARCH=amd64
RUN apt-get update && apt-get install -y --no-install-recommends xz-utils tzdata curl ca-certificates \
    && case "$TARGETARCH" in \
         amd64) A=linux64;    H=3bd3f0fbc19de29dc1ab395ca8539cd4f202d6a95be6a7ff7a8e2ddb966f92da ;; \
         arm64) A=linuxarm64; H=ecc3b94e08441bbb1d1ed4e1d27c6000d8f8e7069a74661db639b8228fce6fdd ;; \
         *) echo "no ffmpeg for $TARGETARCH"; exit 1 ;; esac \
    && curl -fsSL --retry 3 -o /tmp/ffmpeg.tar.xz "$FFMPEG-$A-gpl-8.1.tar.xz" && echo "$H  /tmp/ffmpeg.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/ffmpeg.tar.xz -C /tmp --wildcards '*/bin/ffmpeg' '*/bin/ffprobe' \
    && mv /tmp/ffmpeg-*/bin/ffmpeg /tmp/ffmpeg-*/bin/ffprobe /usr/local/bin/ && chmod 755 /usr/local/bin/ff* \
    && rm -rf /tmp/ffmpeg* && apt-get purge -y xz-utils curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

COPY requirements.lock /tmp/requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore --disable-pip-version-check -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY app/ /app/
RUN chmod -R a+rX,go-w /app
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NVIDIA_DRIVER_CAPABILITIES=compute,video,utility
USER 568:568
EXPOSE 8799
HEALTHCHECK --interval=60s --timeout=10s --start-period=20s --retries=3 \
  CMD ["python3","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8799/health', timeout=5)"]
CMD ["python3","-m","uvicorn","tellynest.main:app","--host","0.0.0.0","--port","8799","--no-access-log","--timeout-graceful-shutdown","2"]
