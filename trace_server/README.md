---
title: svg2pes picture tracing
emoji: 🧵
colorFrom: pink
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

# Picture tracing server for the svg2pes website

The website (https://elenaku.github.io/svg2pes/) converts in the browser, but tracing a picture (PNG, JPG ...)
into a layered SVG needs the lineart vectorizer, which needs a computer. This small server does only that:
the page uploads the picture, the server traces it ("detailed" style), the page opens the SVG.

It runs as a free Hugging Face Space (Docker, CPU basic: 2 cores, 16 GB). lineart is private: it is installed
when the Space starts with the secret `GITHUB_TOKEN`, so it is not in the Space's files or its image.

## Setting it up (once)

1. **GitHub token for lineart.** GitHub → Settings → Developer settings → Personal access tokens → Fine-grained
   tokens → Generate new token: repository access *Only select repositories* → `ElenaKu/lineart`;
   permissions → *Contents: Read-only*. Copy the token.
2. **The Space.** https://huggingface.co → sign up (free) → New Space: name `svg2pes-trace`, SDK *Docker*
   (Blank), hardware *CPU basic (free)*, visibility *Public* (the website must reach it without a password).
   In the Space: Settings → Variables and secrets → *New secret*: name `GITHUB_TOKEN`, value: the token from step 1.
3. **Hugging Face token for GitHub.** huggingface.co → Settings → Access Tokens → Create new token, type *Write*.
   In the svg2pes repo on GitHub: Settings → Secrets and variables → Actions:
   - *Secrets* → New repository secret `HF_TOKEN` = that token;
   - *Variables* → New repository variable `TRACE_SPACE` = `<your HF user name>/svg2pes-trace`;
   - *Variables* → New repository variable `TRACE_URL` = `https://<your HF user name>-svg2pes-trace.hf.space`.
4. GitHub → Actions → *Tracing server* → Run workflow. It copies this folder to the Space, which builds and
   starts (a few minutes; the Space page shows the log). Then Actions → *Deploy to GitHub Pages* → Run workflow,
   so the site learns the server address. From then on both update themselves on every merge.

Check: `https://<your HF user name>-svg2pes-trace.hf.space/` answers `{"service": "svg2pes picture tracing", ...}`.

## Notes

- A free Space sleeps after two days without visitors; the first picture then waits a minute or two while it wakes.
- One picture is traced at a time (lineart uses every core), others wait in a queue of up to 6; a picture of
  1024 px takes about 1-10 minutes. Pictures are deleted as soon as they are traced, SVGs after an hour.
- lineart version: the tag in `start.sh` (`LINEART_TAG`), the same rule as requirements.txt: change only the tag.
- Settings by environment variable: `TRACE_ORIGINS` (sites allowed to call it, comma separated),
  `TRACE_MAX_MB` (largest picture, default 15), `TRACE_MAX_QUEUE` (default 6).
- Local run: `pip install -r requirements.txt lineart@git+https://github.com/ElenaKu/lineart@svg2pes-v1`,
  `uvicorn app:app --port 7860`, then open the site with `?trace=http://localhost:7860`.
