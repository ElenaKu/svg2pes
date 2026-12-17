"""Picture tracing server for the svg2pes website (a Hugging Face Gradio Space, see README.md).

The website runs the converter in the browser, but the lineart vectorizer needs a computer:
a picture (PNG, JPG ...) is sent here, traced into a layered SVG ("detailed" style) and the
page loads that SVG as if the user had opened it.

  POST /trace            multipart "file"   -> {"id": ...}
  GET  /trace/{id}                          -> {"state": queued|working|done|error, "stage", "step", "total", "ahead", "error"}
  GET  /trace/{id}/svg                      -> the SVG (once done)

The Space page itself (Gradio, at /) traces a picture by hand and shows the queue.
One picture is traced at a time (lineart uses every core); the others wait in the queue.
Pictures are deleted as soon as they are traced, SVGs an hour later.

lineart is a private repo: it is installed when the server starts (install_lineart), with the
Space secret GITHUB_TOKEN, into a folder of the running Space, never into the Space's files.
"""
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

LINEART_TAG = 'svg2pes-v1'     # change only the tag to update (lineart main is not used for svg2pes)
LINEART_DIR = os.path.join(os.path.expanduser('~'), 'lineart_pkg')

MAX_BYTES = int(os.environ.get('TRACE_MAX_MB', '15')) * 1024 * 1024
MAX_QUEUE = int(os.environ.get('TRACE_MAX_QUEUE', '6'))
KEEP_S = 3600
ORIGINS = [o.strip() for o in os.environ.get(
    'TRACE_ORIGINS', 'https://elenaku.github.io,http://localhost:8000,http://127.0.0.1:8000').split(',') if o.strip()]
# first bytes of the picture types lineart reads (OpenCV)
MAGIC = (b'\x89PNG', b'\xff\xd8\xff', b'RIFF', b'BM', b'II*\x00', b'MM\x00*')



def install_lineart():
    """pip install lineart (no dependencies: requirements.txt has them) with the secret GITHUB_TOKEN"""
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    try:
        import lineart  # noqa: F401  (already there: a local run)
        return
    except ImportError:
        pass
    if not token:
        raise SystemExit('Space secret GITHUB_TOKEN is missing: add it in the Space settings '
                         '(a GitHub token that can read ElenaKu/lineart)')
    url = f'git+https://x-access-token:{token}@github.com/ElenaKu/lineart@{LINEART_TAG}'
    r = subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-deps', '--no-cache-dir', '--quiet',
                        '--upgrade', '--target', LINEART_DIR, 'lineart @ ' + url], capture_output=True, text=True)
    if r.returncode:
        print((r.stdout + r.stderr).replace(token, '***'), file=sys.stderr)
        raise SystemExit('lineart could not be installed: check that GITHUB_TOKEN can read ElenaKu/lineart')
    sys.path.insert(0, LINEART_DIR)
    os.environ['PYTHONPATH'] = os.pathsep.join(p for p in (LINEART_DIR, os.environ.get('PYTHONPATH')) if p)


app = FastAPI(title='svg2pes picture tracing')
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=['GET', 'POST'], allow_headers=['*'])

jobs = {}            # id -> dict(state, stage, step, total, error, svg, path, t, name)
waiting = []         # ids in the queue, oldest first
todo = queue.Queue()
lock = threading.Lock()


def _clean():
    now = time.time()
    with lock:
        for k in [k for k, j in jobs.items() if j['state'] in ('done', 'error') and now - j['t'] > KEEP_S]:
            del jobs[k]


def _worker():
    import lineart
    while True:
        jid = todo.get()
        with lock:
            job = jobs.get(jid)
            if jid in waiting:
                waiting.remove(jid)
        if job is None:
            continue
        job['state'] = 'working'

        def progress(stage, step=0, total=0, job=job):
            job['stage'], job['step'], job['total'] = str(stage), step, total

        try:
            r = lineart.vectorize(job['path'], style='detailed', upscayl='', progress=progress)
            job['svg'] = r.svg.encode('utf-8')
            job['state'] = 'done'
        except Exception as e:      # a picture lineart cannot read or trace
            job['state'], job['error'] = 'error', f'{type(e).__name__}: {e}'[:300]
        finally:
            try:
                os.remove(job['path'])
            except OSError:
                pass
            job['t'] = time.time()


@app.get('/healthz')
def healthz():
    return {'ok': True}


@app.post('/trace')
async def trace(file: UploadFile = File(...)):
    _clean()
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f'the picture is bigger than {MAX_BYTES // 1024 // 1024} MB')
    return {'id': submit(data)}


def submit(data):
    """queue a picture (bytes) -> job id; HTTPException when it cannot be taken"""
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f'the picture is bigger than {MAX_BYTES // 1024 // 1024} MB')
    if not data.startswith(MAGIC):
        raise HTTPException(415, 'not a PNG, JPG, WEBP, BMP or TIFF picture')
    with lock:
        if len(waiting) >= MAX_QUEUE:
            raise HTTPException(503, 'the tracing queue is full, try again in a few minutes')
        jid = uuid.uuid4().hex
        fd, path = tempfile.mkstemp(suffix='.img')
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        jobs[jid] = dict(state='queued', stage='', step=0, total=0, error='', svg=None, path=path, t=time.time())
        waiting.append(jid)
    todo.put(jid)
    return jid


@app.get('/trace/{jid}')
def status(jid: str):
    job = jobs.get(jid)
    if job is None:
        raise HTTPException(404, 'unknown or expired job')
    ahead = waiting.index(jid) if jid in waiting else 0
    return {k: job[k] for k in ('state', 'stage', 'step', 'total', 'error')} | {'ahead': ahead}


@app.get('/trace/{jid}/svg')
def svg(jid: str):
    job = jobs.get(jid)
    if job is None or job['state'] != 'done':
        raise HTTPException(404, 'not ready')
    return Response(job['svg'], media_type='image/svg+xml')


def ui():
    """the Space page: trace a picture by hand (the same queue as the website)"""
    import gradio as gr

    def run(path):
        if not path:
            yield 'Choose a picture first.', None
            return
        _clean()
        try:
            with open(path, 'rb') as f:
                jid = submit(f.read(MAX_BYTES + 1))
        except HTTPException as e:
            yield f'Not traced: {e.detail}', None
            return
        t0 = time.time()
        while True:
            job = jobs.get(jid)
            if job is None:
                yield 'The job was lost, try again.', None
                return
            if job['state'] == 'error':
                yield 'Not traced: ' + job['error'], None
                return
            if job['state'] == 'done':
                out = os.path.join(tempfile.mkdtemp(), os.path.splitext(os.path.basename(path))[0] + '_lineart.svg')
                with open(out, 'wb') as f:
                    f.write(job['svg'])
                yield f'Done in {time.time() - t0:.0f} s.', out
                return
            if job['state'] == 'queued':
                msg = f'Waiting for {waiting.index(jid) + 1 if jid in waiting else 1} picture(s) ahead ...'
            else:
                msg = f"Step {job['step']} of {job['total']}: {job['stage']}" if job['total'] else 'Starting ...'
            yield f'{msg} ({time.time() - t0:.0f} s)', None
            time.sleep(2)

    with gr.Blocks(title='svg2pes picture tracing') as demo:
        gr.Markdown('# svg2pes picture tracing\nTraces a picture (PNG, JPG) into a layered SVG with lineart '
                    '("detailed" style) for [svg2pes](https://elenaku.github.io/svg2pes/). The website uses this '
                    'server by itself: drop a picture on the site. Here a picture can be traced by hand.')
        pic = gr.File(label='Picture (PNG, JPG)', file_types=['image'], type='filepath')
        go = gr.Button('Trace', variant='primary')
        status = gr.Markdown()
        svg = gr.File(label='SVG')
        go.click(run, pic, [status, svg])
    return demo


def main():
    """the Space starts here (app.py): lineart, the tracing thread, the API and the page on port 7860"""
    install_lineart()
    threading.Thread(target=_worker, daemon=True).start()
    import gradio as gr
    import uvicorn
    gr.mount_gradio_app(app, ui(), path='/')      # after the /trace routes, so they come first
    uvicorn.run(app, host='0.0.0.0', port=int(os.environ.get('PORT', '7860')))
