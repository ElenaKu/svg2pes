# Web interface for svg2pes: docker build -t svg2pes . && docker run -p 8000:8000 svg2pes
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib PORT=8000
WORKDIR /app

COPY requirements.txt ./
COPY web/requirements.txt web/
# lineart (private repo, command-line picture input) is left out of the web server
RUN grep -v '^lineart' requirements.txt > /tmp/req.txt && sed -i 's#\.\./requirements.txt#/tmp/req.txt#' web/requirements.txt \
    && pip install --no-cache-dir -r web/requirements.txt

COPY *.py ./
COPY web/ web/
COPY fonts/ fonts/

RUN useradd --create-home --uid 1000 app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz')"
# most hosts (Render, Railway, Fly, Cloud Run, HF Spaces) pass the port in $PORT
CMD ["sh", "-c", "uvicorn web.app:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
