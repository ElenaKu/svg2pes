# Embry Stitch (svg2pes) web interface: running and hosting

The site can run in two ways; the page is the same:

* **In the browser, no server (GitHub Pages).** The Python program runs right in the browser via Pyodide. Address: https://elenaku.github.io/svg2pes/. Updated automatically after every merge into `main`.
* **On a server (FastAPI).** Conversion runs on the server; you need hosting with Python or Docker. Options below.

## GitHub Pages (no server)

One-time setup: in the repository, **Settings → Pages → Build and deployment → Source: GitHub Actions**. After that the `.github/workflows/pages.yml` workflow builds the site (`python web/build_pages.py`) and publishes it on every push to `main`; to run it by hand use **Actions → GitHub Pages → Run workflow**.

How it works: `web/static/worker.js` loads Pyodide 0.29.5 and the libraries from cdn.jsdelivr.net in the background (about 60 MB; the browser caches them, so later visits are fast), then the converter sources. Files are never uploaded. On a computer loading takes 10–30 s, and conversion is about 1.5–2 times slower than on a server; slower still on a phone.

To try the build locally: `python web/build_pages.py _site`, then `python -m http.server -d _site 8000` and open http://localhost:8000.

The shared logic (form options, value checks, conversion) lives in `web/core.py` and is used by both the server and the browser version.

What the page does: load an SVG, choose the layer and the hoop (the size is fitted automatically), choose the bridge mode, fine-tune under "Advanced", view the embroidery preview and an animated needle route, see stats (stitches, jumps, size, time) and download the PES. Files are not stored on the server.

## Run on your own computer

Windows:

```
py -m pip install -r web\requirements.txt
py -m uvicorn web.app:app --port 8000
```

Linux/macOS: the same with `python3`. Then open http://localhost:8000.

## Docker

```
docker build -t svg2pes .
docker run -p 8000:8000 svg2pes
```

The image listens on the port from the `PORT` variable (8000 by default), so Render, Railway, Fly.io, Google Cloud Run and Hugging Face Spaces accept it unchanged.

## Where to host the server version

One conversion takes 5–15 seconds and about 200 MB of memory for a 4×4" design (more for larger hoops). A 512 MB plan is enough for one conversion at a time.

| Option | Price | Pros | Cons |
|---|---|---|---|
| **Render** (render.com) | free / from $7 a month | The repository already has `render.yaml`: New → Blueprint → pick the repository, done | The free plan sleeps after 15 minutes without visits, first load ~1 minute; 512 MB memory |
| **Hugging Face Spaces** (Docker) | free | 2 vCPU and 16 GB memory for free, plenty | Address like `name-svg2pes.hf.space`; sleeps after 48 h without visits |
| **Railway** / **Fly.io** | from ~$5 a month | Does not sleep, custom domain | Needs a card |
| **VPS** (Hetzner, DigitalOcean, etc.) | from ~$4–6 a month | Full control, custom domain | You update the server yourself |

### Render

1. Sign in to render.com with GitHub.
2. New → Blueprint → pick the `svg2pes` repository. Render reads `render.yaml` and builds the Docker image.
3. A few minutes later the site is available at an address like `https://svg2pes.onrender.com`. It updates itself after every commit to `main`.

### Hugging Face Spaces

1. huggingface.co → New Space → SDK: **Docker** → Blank.
2. Upload `Dockerfile`, the `*.py` files, `requirements.txt` and the `web/` folder to the Space (or link it to GitHub).
3. Add the line `app_port: 8000` to the settings block at the top of the Space's own `README.md`.

### VPS with Docker

```
git clone https://github.com/ElenaKu/svg2pes && cd svg2pes
docker build -t svg2pes .
docker run -d --restart unless-stopped -p 80:8000 svg2pes
```

For HTTPS and a custom domain put Caddy in front: a `Caddyfile` with one line `mydomain.com { reverse_proxy localhost:8000 }`, and start the container with `-p 127.0.0.1:8000:8000`.

## Settings via environment variables

| Variable | Default | What it does |
|---|---|---|
| `PORT` | 8000 | Server port |
| `MAX_JOBS` | 2 | How many conversions run at once (the rest wait). Use 1 with 512 MB of memory |
| `MAX_UPLOAD_MB` | 15 | Largest accepted SVG |
| `MAX_SIZE_MM` | 300 | Largest design size |
| `MAX_PPMM` | 30 | Largest raster resolution |

## How it is built

- `svg2pes.py` can be used as a library: `svg2pes.convert("file.svg", size=95, bridge=1.5)` returns the PES bytes, stats and stitch points.
- The form on the site is generated from the command-line options (`svg2pes.build_parser()`), so a new converter option appears on the page right away. Its display name and hint go into `LABELS` in `web/core.py`.
- API: `GET /api/options`, `POST /api/inspect`, `POST /api/convert`; docs at `/api/docs`.
