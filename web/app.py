"""
Web interface for svg2pes.py (server version).

The options, validation and conversion live in web/core.py, shared with the
browser-only version (web/static/worker.js, Pyodide) published on GitHub Pages.

    uvicorn web.app:app --host 0.0.0.0 --port 8000      (run from the repo root)

Endpoints
  GET  /                 the single-page UI (web/static/index.html)
  GET  /legend.html      the stitch legend (legend.py), sewn on first request
  GET  /api/options      converter options, generated from svg2pes.build_parser();
                         `pictures`: can this server trace pictures (lineart installed)?
  POST /api/trace        multipart `file` with a PNG, JPG or WebP: {svg}, traced by lineart; with
                         `sketch` (size, mm) as sketch embroidery: stitch lines, no fills
  POST /api/inspect      multipart `file`: layers found in the SVG + design aspect ratio
  POST /api/view         multipart `file` with a PES: stitch path, threads, statistics
  POST /api/convert      multipart `file` + `options` (JSON): PES (base64), stats,
                         stitch path for the preview; a drawing from /api/trace is made
                         ready for the size first, unless `as_drawn` is 1
  POST /api/export       JSON {format, pes} or {format, base, hoopings}: the result as
                         DST, JEF, EXP, VP3, XXX or PEC (base64)
  POST /api/cfpack       multipart `file` + `req` (JSON): Creative Fabrica listing pack ZIP
  POST /api/recolour     JSON {pes, colours {index: '#rrggbb'}, threads}: the same PES with
                         other thread colours (base64) and its thread list
  POST /api/reorder      JSON {pes, order, base, threads}: the same PES with its thread colours
                         sewn in another order, its thread list and what the order changes
  GET  /healthz          liveness probe for hosting platforms

Nothing is stored on the server: every upload lives in a temp file only for the
duration of the request.

Environment variables
  MAX_UPLOAD_MB   largest accepted SVG (default 15)
  MAX_JOBS        conversions running at the same time (default 2)
  MAX_SIZE_MM     largest allowed design size (default 300)
  MAX_PPMM        largest allowed raster resolution (default 30)
"""
import asyncio
import json
import os
import tempfile
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

try:
    from . import core
except ImportError:                       # run as a plain module from web/
    import core
import picture  # noqa: E402 - core puts the repo root on sys.path

MAX_UPLOAD = int(float(os.environ.get('MAX_UPLOAD_MB', 15)) * 1024 * 1024)
MAX_JOBS = int(os.environ.get('MAX_JOBS', 2))
core.LIMITS['size_mm'] = float(os.environ.get('MAX_SIZE_MM', 300))
core.LIMITS['ppmm'] = float(os.environ.get('MAX_PPMM', 30))
STATIC = Path(__file__).resolve().parent / 'static'

# kept as module attributes for callers of the old app.py API
option_schema = core.option_schema

app = FastAPI(title='Embry Stitch', docs_url='/api/docs', redoc_url=None)
_jobs = asyncio.Semaphore(MAX_JOBS)


def clean_options(raw):
    try:
        return core.clean_options(raw)
    except core.UserError as e:
        raise HTTPException(e.status, e.message)


async def _save_upload(file: UploadFile) -> str:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f'File is larger than {MAX_UPLOAD // (1024 * 1024)} MB')
    chart = data[:2] == b'\x10\x05'          # Pattern Maker .xsd cross-stitch chart
    pes = core.is_pes(data)                  # Brother PES embroidery, for the viewer
    if not chart and not pes and b'<svg' not in data[:65536]:
        raise HTTPException(400, 'This does not look like an SVG file, an .xsd cross-stitch chart or a PES file')
    fd, path = tempfile.mkstemp(suffix='.xsd' if chart else '.pes' if pes else '.svg')
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    return path


async def _call(func, *a, **kw):
    try:
        return await run_in_threadpool(func, *a, **kw)
    except core.UserError as e:
        raise HTTPException(e.status, e.message)


@app.get('/healthz')
def healthz():
    return {'ok': True}


@app.get('/api/options')
def api_options():
    return dict(core.options_payload(), pictures=picture.available())


@app.post('/api/inspect')
async def api_inspect(file: UploadFile = File(...), layer: str = Form(''),
                      fills_layer: str = Form(''), mode: str = Form('outlines')):
    path = await _save_upload(file)
    try:
        return await _call(core.inspect, path, layer, fills_layer, mode)
    finally:
        os.unlink(path)


def _trace(data, ext, sketch=None):
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'picture' + ext)
        with open(src, 'wb') as f:
            f.write(data)
        if sketch:
            return core.run(picture.sketch, src, picture.size_field(sketch))
        return core.run(picture.vectorize, src)


@app.post('/api/trace')
async def api_trace(file: UploadFile = File(...), sketch: float = Form(0)):
    """a picture as an SVG drawing: {svg}; sketch: as sketch embroidery of this size (mm)"""
    if sketch and not 5 <= sketch <= core.LIMITS['size_mm']:
        raise HTTPException(422, 'size is out of range')
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f'File is larger than {MAX_UPLOAD // (1024 * 1024)} MB')
    ext = picture.picture_ext(data)
    if not ext:
        raise HTTPException(400, 'This does not look like a PNG, JPG or WebP picture')
    if not picture.available():
        raise HTTPException(501, picture.MISSING)
    async with _jobs:
        return {'svg': await _call(_trace, data, ext, sketch)}


def _ready(path, size):
    """a drawing traced from a picture: its lines and colour pieces for the size it is sewn at"""
    with open(path, encoding='utf-8', errors='replace') as f:
        svg = f.read()
    if picture.is_traced(svg) and picture.available():
        svg = core.run(picture.for_field, svg, picture.size_field(size))
        with open(path, 'w', encoding='utf-8') as f:
            f.write(svg)


@app.post('/api/convert')
async def api_convert(file: UploadFile = File(...), options: str = Form('{}'), as_drawn: str = Form('')):
    try:
        raw = json.loads(options)
        assert isinstance(raw, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, 'options must be a JSON object')
    opts = clean_options(raw)
    path = await _save_upload(file)
    try:
        async with _jobs:
            if as_drawn != '1' and path.endswith('.svg'):
                await _call(_ready, path, opts.get('size') or core.svg2pes.default_options()['size'])
            return JSONResponse(await _call(core.convert, path, opts))
    finally:
        os.unlink(path)


@app.post('/api/parts')
async def api_parts(file: UploadFile = File(...)):
    """the SVG regrouped by parts of the drawing: {svg, parts, notes}"""
    path = await _save_upload(file)
    try:
        async with _jobs:
            return JSONResponse(await _call(core.group_parts, path))
    finally:
        os.unlink(path)


@app.post('/api/cleanup')
async def api_cleanup(file: UploadFile = File(...), req: str = Form('{}')):
    """the SVG tidied for embroidery: req JSON {size, threads, min_area, min_width}; {svg, notes}"""
    try:
        body = json.loads(req)
        assert isinstance(body, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, 'req must be a JSON object')
    path = await _save_upload(file)
    try:
        async with _jobs:
            return JSONResponse(await _call(core.clean_svg, path, body))
    finally:
        os.unlink(path)


@app.post('/api/text')
async def api_text(req: str = Form('{}'), font: UploadFile | None = File(None)):
    """text written in a font, as an SVG drawing: req JSON {text, font, weight, align, line_gap,
    letter_space, colour}; font: the user's own .ttf / .otf file (optional). {svg, notes}"""
    try:
        body = json.loads(req)
        assert isinstance(body, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, 'req must be a JSON object')
    data = None
    if font is not None:
        data = await font.read(30 * 1024 * 1024 + 1)
    async with _jobs:
        return JSONResponse(await _call(core.make_text, body, data))


@app.get('/fonts/fonts.json')
def font_list():
    """the fonts that come with svg2pes, for the page's text panel"""
    import lettering
    return JSONResponse(lettering.font_list())


@app.post('/api/view')
async def api_view(file: UploadFile = File(...)):
    path = await _save_upload(file)
    try:
        return JSONResponse(await _call(core.view_pes, path))
    finally:
        os.unlink(path)

@app.post('/api/export')
async def api_export(req: dict = Body(...)):
    """the PES of a finished conversion in another format: {format, pes} or
    {format, base, hoopings}; returns {name, data (base64)}"""
    return await _call(core.export, req)


@app.post('/api/cfpack')
async def api_cfpack(file: UploadFile = File(...), req: str = Form('{}')):
    """Creative Fabrica listing pack: multipart `file` + `req` (JSON {options, hoops, formats,
    title, style, name}); returns {name, data (base64 ZIP), sizes, listing}"""
    try:
        body = json.loads(req)
        assert isinstance(body, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, 'req must be a JSON object')
    path = await _save_upload(file)
    try:
        async with _jobs:
            return JSONResponse(await _call(core.cf_pack, path, body))
    finally:
        os.unlink(path)


@app.post('/api/recolour')
async def api_recolour(req: dict = Body(...)):
    """the PES of a finished design with other thread colours: {pes, colours, threads}"""
    return await _call(core.recolour, req)


@app.post('/api/reorder')
async def api_reorder(req: dict = Body(...)):
    """the PES of a finished design with its threads sewn in another order: {pes, order, base, threads}"""
    return await _call(core.reorder, req)


@app.get('/')
def index():
    return FileResponse(STATIC / 'index.html')


LEGEND = Path(tempfile.gettempdir()) / 'svg2pes_legend'


def _legend_page():
    """the stitch legend (legend.py), sewn once per server start (about half a minute)"""
    page = LEGEND / 'legend.html'
    if not page.exists():
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        import legend
        LEGEND.mkdir(parents=True, exist_ok=True)
        legend.write(str(LEGEND))
    return page


@app.get('/legend.html')
async def legend_page():
    return FileResponse(await run_in_threadpool(_legend_page))


@app.get('/legend/{name}')
def legend_picture(name: str):
    f = LEGEND / 'legend' / Path(name).name
    if not f.is_file():
        raise HTTPException(404)
    return FileResponse(f)


app.mount('/static', StaticFiles(directory=STATIC), name='static')
app.mount('/fonts', StaticFiles(directory=STATIC.parent.parent / 'fonts'), name='fonts')
