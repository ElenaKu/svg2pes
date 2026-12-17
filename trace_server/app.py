"""Picture tracing server for the svg2pes website (a Hugging Face Space, see README.md).

The website runs the converter in the browser, but the lineart vectorizer needs a computer:
a picture (PNG, JPG ...) is sent here, traced into a layered SVG ("detailed" style) and the
page loads that SVG as if the user had opened it.

  POST /trace            multipart "file"   -> {"id": ...}
  GET  /trace/{id}                          -> {"state": queued|working|done|error, "stage", "step", "total", "ahead", "error"}
  GET  /trace/{id}/svg                      -> the SVG (once done)

One picture is traced at a time (lineart uses every core); the others wait in the queue.
Pictures are deleted as soon as they are traced, SVGs an hour later.
"""
import os
import queue
import tempfile
import threading
import time
import uuid

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

MAX_BYTES = int(os.environ.get('TRACE_MAX_MB', '15')) * 1024 * 1024
MAX_QUEUE = int(os.environ.get('TRACE_MAX_QUEUE', '6'))
KEEP_S = 3600
ORIGINS = [o.strip() for o in os.environ.get(
    'TRACE_ORIGINS', 'https://elenaku.github.io,http://localhost:8000,http://127.0.0.1:8000').split(',') if o.strip()]
# first bytes of the picture types lineart reads (OpenCV)
MAGIC = (b'\x89PNG', b'\xff\xd8\xff', b'RIFF', b'BM', b'II*\x00', b'MM\x00*')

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


@app.on_event('startup')
def _start():
    threading.Thread(target=_worker, daemon=True).start()


@app.get('/')
def root():
    return {'service': 'svg2pes picture tracing', 'queue': len(waiting)}


@app.get('/healthz')
def healthz():
    return {'ok': True}


@app.post('/trace')
async def trace(file: UploadFile = File(...)):
    _clean()
    data = await file.read(MAX_BYTES + 1)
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
    return {'id': jid}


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
