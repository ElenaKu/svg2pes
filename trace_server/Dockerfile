# Picture tracing server for the svg2pes website (Hugging Face Space, Docker SDK; see README.md).
# lineart is a private repo, so it is NOT built into this image (a public Space's image can be pulled
# by anyone): its dependencies are, and lineart itself is installed when the Space starts, with the
# Space secret GITHUB_TOKEN (start.sh).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NUMBA_CACHE_DIR=/tmp/numba \
    PATH=/home/user/.local/bin:$PATH
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py start.sh ./

RUN useradd --create-home --uid 1000 user && chmod +x start.sh
USER user
EXPOSE 7860
CMD ["./start.sh"]
