# Tellynest: Python + a pinned static ffmpeg/ffprobe with NVENC (same build as Tunerkit's NVIDIA image).
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

ARG FFMPEG_URL=https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-12-12-12-49/ffmpeg-n8.1.4-18-g22b33bc196-linux64-gpl-8.1.tar.xz
ADD --checksum=sha256:8bc027d5bb5730fbf28848963c1f77eb86545184ae8f696d4ad08fef95490e75 ${FFMPEG_URL} /tmp/ffmpeg.tar.xz
RUN apt-get update && apt-get install -y --no-install-recommends xz-utils tzdata \
    && tar -xJf /tmp/ffmpeg.tar.xz -C /tmp --wildcards '*/bin/ffmpeg' '*/bin/ffprobe' \
    && mv /tmp/ffmpeg-*/bin/ffmpeg /tmp/ffmpeg-*/bin/ffprobe /usr/local/bin/ && chmod 755 /usr/local/bin/ff* \
    && rm -rf /tmp/ffmpeg* && apt-get purge -y xz-utils && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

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
