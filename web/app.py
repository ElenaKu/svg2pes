"""
Web interface for svg2pes.py.

    uvicorn web.app:app --host 0.0.0.0 --port 8000      (run from the repo root)

Endpoints
  GET  /                 the single-page UI (web/static/index.html)
  GET  /api/options      converter options, generated from svg2pes.build_parser()
  POST /api/inspect      multipart `file`: layers found in the SVG + design aspect ratio
  POST /api/convert      multipart `file` + `options` (JSON): PES (base64), stats,
                         stitch path for the preview
  GET  /healthz          liveness probe for hosting platforms

Nothing is stored on the server: every upload lives in a temp file only for the
duration of the request.

Environment variables
  MAX_UPLOAD_MB   largest accepted SVG (default 15)
  MAX_JOBS        conversions running at the same time (default 2)
  MAX_SIZE_MM     largest allowed design size (default 300)
  MAX_PPMM        largest allowed raster resolution (default 30)
"""
import argparse
import asyncio
import base64
import io
import json
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import svg2pes  # noqa: E402
import handfill  # noqa: E402
import crossstitch  # noqa: E402

MAX_UPLOAD = int(float(os.environ.get('MAX_UPLOAD_MB', 15)) * 1024 * 1024)
MAX_JOBS = int(os.environ.get('MAX_JOBS', 2))
MAX_SIZE_MM = float(os.environ.get('MAX_SIZE_MM', 300))
MAX_PPMM = float(os.environ.get('MAX_PPMM', 30))
STATIC = Path(__file__).resolve().parent / 'static'

# options that are internal to the CLI and never shown in the form
HIDDEN = {'help', 'input', 'output', 'preview', 'no_preview'}
# shown at the top of the form, in this order; everything else goes to "advanced"
PRIMARY = ['mode', 'layer', 'fills_layer', 'size', 'fabric', 'cross', 'line', 'fill', 'colors', 'hand_style', 'angle',
           'bridge', 'stitch']
# options used by both modes; handfill options come from handfill.OPTION_DESTS,
# everything else belongs to the outlines mode (the form hides the other mode's fields)
SHARED = {'mode', 'size', 'ppmm'}
# Russian names for choice values
CHOICE_LABELS = {
    'mode': {'outlines': 'контуры: бегущий стежок по слою outlines',
             'handfill': 'цветная ручная заливка из слоя fills',
             'both': 'заливка и обводка: сначала цвета, потом контуры сверху',
             'cross': 'вышивка крестом: крест и полукрест из слоя fills, контуры сверху'},
    'fabric': {'light': 'светлая', 'dark': 'тёмная', 'both': 'обе (здесь показывается светлая)'},
    'hand_style': {'hatch': 'штриховка: редкие ряды, лёгкая',
                   'longshort': '«длинный-короткий», как ручная',
                   'satin': 'ручная гладь, плотнее'},
    'fill': {'none': 'нет, только контуры', 'auto': 'авто: гладь или татами',
             'satin': 'гладь (сатин)', 'tatami': 'татами',
             'contour': 'контурная (повторяет форму)', 'spiral': 'спираль', 'waves': 'волны',
             'grid': 'сетка', 'circles': 'круги', 'light': 'лёгкая редкая', 'applique': 'аппликация'},
    'line': {'run': 'бегущий стежок', 'triple': 'тройной стежок', 'satin': 'узкая гладь',
             'satin-var': 'гладь переменной ширины', 'zigzag': 'зигзаг', 'feather': 'ёлочка',
             'blanket': 'петельный (обмёточный)', 'wave': 'волна'},
}
# Russian labels; options without a label here show their English --help text
LABELS = {
    'mode': ('Что вышивать', 'Заливка шьётся мягкими наклонными стежками. В режиме «заливка и обводка» контуры ложатся сверху отдельной ниткой'),
    'layer': ('Слой SVG', 'Из какого слоя брать контуры'),
    'size': ('Размер, мм', 'Длинная сторона дизайна'),
    'bridge': ('Самый длинный мостик, мм',
               'Разрозненные куски соединяются стежками не длиннее этого. '
               'Больше 100 означает без прыжков совсем; 1,5 оставляет только невидимые мостики'),
    'stitch': ('Длина стежка, мм', 'Самый длинный бегущий стежок'),
    'min_stitch': ('Мин. стежок на кривых, мм', 'На изгибах стежок укорачивается до этой длины'),
    'min_drop': ('Сливать стежки короче, мм', 'Короткие стежки объединяются, если это не портит форму'),
    'tol': ('Точность на кривых, мм', 'Насколько стежок может отходить от линии'),
    'blob_width': ('Пятна шире, мм', 'Чёрные пятна шире этого прошиваются по контуру'),
    'speck': ('Отбросить крапинки меньше, мм', ''),
    'spur': ('Отбросить «усики» короче, мм', ''),
    'min_piece': ('Отбросить куски короче, мм', ''),
    'smooth': ('Сглаживание линий', ''),
    'ppmm': ('Разрешение растра, пикс/мм', 'Больше означает точнее, но медленнее'),
    # fill mode (lands from a parallel branch; harmless if absent)
    'fill': ('Заливка чёрных пятен', 'Авто: гладь для узких областей, татами для широких; аппликация с остановками машины'),
    'satin_max': ('Гладь не шире, мм', 'Области шире заливаются татами'),
    'density': ('Плотность заливки, мм', 'Расстояние между рядами'),
    'tatami_stitch': ('Стежок татами, мм', ''),
    'pull_comp': ('Компенсация стяжки, мм', ''),
    'underlay': ('Подстилающий слой', 'Подкладка под гладь и татами'),
    'line': ('Вид линии', 'Как шить линии рисунка'),
    'line_width': ('Ширина линии, мм', 'Для глади, зигзага и декоративных строчек'),
    'deco_step': ('Шаг узора, мм', 'Для зигзага, ёлочки, петельного и волны'),
    'pattern_spacing': ('Шаг узорной заливки, мм', 'Расстояние между линиями волн, сетки, кругов и лёгкой заливки'),
    'applique_min': ('Аппликация от, мм²', 'Меньшие области шьются гладью'),
    'no_underlay': ('Без подстилающего слоя', 'Не шить подкладку под гладь и татами'),
    # cross-stitch mode (crossstitch.py)
    'fabric': ('Ткань', 'Дизайн считается под цвет ткани: полукрест на светлой ткани светлее нитки, на тёмной темнее'),
    'cross': ('Размер крестика, мм', '2 мм: около 47 крестиков на пяльцы 4×4 дюйма'),
    'cross_passes': ('Проходов по каждому стежку', '2 выглядит как ручная вышивка мулине'),
    'knot_area': ('Узелок вместо области меньше, мм²', 'Пусто: полторы клетки'),
    # hand-stitch fill mode (handfill.py)
    'fills_layer': ('Слой с заливками', 'Цветные области, обычно fills'),
    'colors': ('Цветов ниток', 'Похожие оттенки объединяются в столько цветов'),
    'hand_style': ('Вид стежков', 'Все варианты мягкие, не плотная машинная заливка'),
    'angle': ('Наклон стежков, °', 'От горизонтали. Плюс: наклон справа налево (верх стежка слева, как \\), '
              'минус: в другую сторону (/)'),
    'spacing': ('Расстояние между рядами, мм', 'Пусто: по виду стежков (1 / 0,6 / 0,45)'),
    'hand_stitch': ('Длина стежка, мм', 'Пусто: по виду стежков (3 / 4,5 / 6)'),
    'jitter': ('Неровность стежков', 'От 0 до 0,6. Пусто: по виду стежков'),
    'min_area': ('Убрать пятнышки меньше, мм²', 'Сливаются с соседним цветом'),
    'grow': ('Закрыть щели между цветами до, мм', ''),
    'max_connect': ('Соединять куски стежком ближе, мм', 'Дальше: прыжок с обрезкой'),
    'outline_color': ('Цвет нитки обводки', 'В формате #rrggbb, например #000000 (чёрный) или #5a3b2e'),
    'hidden_travel': ('Переходы под следующими цветами',
                      'Куски одного цвета соединяются стежками, которые потом закроет другой цвет. '
                      'Без этого будут прыжки с обрезкой'),
    'seed': ('Вариант случайного узора', 'Другое число даёт другой рисунок неровностей'),
}

app = FastAPI(title='SVG → PES', docs_url='/api/docs', redoc_url=None)
_jobs = asyncio.Semaphore(MAX_JOBS)


# ---------------------------------------------------------------------------
# option schema from the CLI parser
# ---------------------------------------------------------------------------
def _jsonable(v):
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    if isinstance(v, tuple):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    return v


def _modes(dest):
    """modes in which the form shows an option (None = always)"""
    if dest in SHARED:
        return None
    if dest in crossstitch.OPTION_DESTS:
        return ['cross']
    if dest == 'outline_color':
        return ['both', 'cross']
    if dest in ('fills_layer', 'colors', 'grow', 'seed'):
        return ['handfill', 'both', 'cross']
    if dest in handfill.OPTION_DESTS:
        return ['handfill', 'both']
    return ['outlines', 'both', 'cross']


def option_schema():
    out = []
    for a in svg2pes.build_parser()._actions:
        if a.dest in HIDDEN or not a.option_strings:
            continue
        if isinstance(a, (argparse._StoreTrueAction, argparse._StoreFalseAction,
                          argparse.BooleanOptionalAction)):
            kind = 'bool'
        elif a.choices:
            kind = 'choice'
        elif a.type in (float, int):
            kind = 'number'
        else:
            kind = 'text'
        label, hint = LABELS.get(a.dest, (a.dest.replace('_', ' '), ''))
        out.append(dict(name=a.dest, kind=kind, default=_jsonable(a.default),
                        choices=list(a.choices) if a.choices else None,
                        choice_labels=CHOICE_LABELS.get(a.dest, {}),
                        integer=a.type is int, label=label, hint=hint or (a.help or ''),
                        flag=a.option_strings[-1], primary=a.dest in PRIMARY,
                        modes=_modes(a.dest)))
    out.sort(key=lambda o: (not o['primary'],
                            PRIMARY.index(o['name']) if o['primary'] else 0))
    return out


def clean_options(raw):
    """validate user options against the schema: types, choices, sane limits"""
    schema = {o['name']: o for o in option_schema()}
    opts = {}
    for k, v in raw.items():
        o = schema.get(k)
        if o is None or v is None:
            continue                     # UI-only fields (hoop, ...) / empty = default
        try:
            if o['kind'] == 'bool':
                v = bool(v)
            elif o['kind'] == 'number':
                v = int(v) if o['integer'] else float(v)
                if not np.isfinite(v) or v < 0:
                    raise ValueError
            elif o['kind'] == 'choice':
                if v not in o['choices']:
                    raise ValueError
            else:
                v = str(v)[:200]
        except (TypeError, ValueError):
            raise HTTPException(400, f'Неверное значение параметра «{o["label"]}»: {v!r}')
        opts[k] = v
    if 'size' in opts and not 5 <= opts['size'] <= MAX_SIZE_MM:
        raise HTTPException(400, f'Размер должен быть от 5 до {MAX_SIZE_MM:g} мм')
    if 'ppmm' in opts and not 5 <= opts['ppmm'] <= MAX_PPMM:
        raise HTTPException(400, f'Разрешение должно быть от 5 до {MAX_PPMM:g} пикс/мм')
    if 'stitch' in opts and opts['stitch'] < 0.5:
        raise HTTPException(400, 'Стежок не может быть короче 0,5 мм')
    return opts


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
async def _save_upload(file: UploadFile) -> str:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f'Файл больше {MAX_UPLOAD // (1024 * 1024)} МБ')
    if b'<svg' not in data[:65536]:
        raise HTTPException(400, 'Это не похоже на SVG-файл')
    fd, path = tempfile.mkstemp(suffix='.svg')
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    return path


def _layers(path):
    """top-level groups: Inkscape layers first, otherwise any <g> with an id"""
    root = ET.parse(path).getroot()
    ink = '{http://www.inkscape.org/namespaces/inkscape}'
    layers, groups = [], []
    for el in root.iter():
        if svg2pes._local(el.tag) != 'g' or not el.get('id'):
            continue
        item = dict(id=el.get('id'), label=el.get(ink + 'label') or el.get('id'))
        (layers if el.get(ink + 'groupmode') == 'layer' else groups).append(item)
    return layers or groups[:50]


def _aspect(path, *layers):
    polys = []
    for layer in layers:
        polys += list(svg2pes.outline_polygons(path, layer, tol=5.0)[0])
    allp = np.vstack(polys)
    w, h = allp.max(0) - allp.min(0)
    return float(w / h) if h > 0 else 1.0


def _rgb_png(rgb, ppmm, out_ppmm=8):
    from PIL import Image
    k = max(1, int(round(ppmm / out_ppmm)))
    img = Image.fromarray(rgb[::k, ::k])
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def _mask_png(mask, ppmm, out_ppmm=8):
    from PIL import Image
    h, w = mask.shape
    k = max(1, int(round(ppmm / out_ppmm)))
    small = mask[: h - h % k, : w - w % k].reshape(h // k, k, w // k, k).max(axis=(1, 3))
    img = Image.fromarray(np.where(small, 0, 255).astype(np.uint8)).convert('1')
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def _run(func, *a, **kw):
    try:
        return func(*a, **kw)
    except SystemExit as e:              # svg2pes reports bad input with SystemExit
        msg = str(e)
        if 'not found or empty' in msg:
            msg = f'Слой «{msg.split(chr(34))[1]}» не найден или пуст. Выберите другой слой.'
        raise HTTPException(422, msg or 'Не удалось прочитать SVG')
    except ET.ParseError as e:
        raise HTTPException(422, f'SVG повреждён: {e}')
    except HTTPException:
        raise
    except MemoryError:
        raise HTTPException(422, 'Слишком большой размер или разрешение')
    except Exception as e:  # noqa: BLE001 - show the reason to the user
        raise HTTPException(422, f'Ошибка конвертации: {type(e).__name__}: {e}')


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------
@app.get('/healthz')
def healthz():
    return {'ok': True}


@app.get('/api/options')
def api_options():
    return {'options': option_schema()}


@app.post('/api/inspect')
async def api_inspect(file: UploadFile = File(...), layer: str = Form(''),
                      fills_layer: str = Form(''), mode: str = Form('outlines')):
    path = await _save_upload(file)
    try:
        layers = await run_in_threadpool(_run, _layers, path)
        ids = [l['id'] for l in layers]
        defaults = svg2pes.default_options()

        def pick(want, default):
            return want if want in ids else (default if default in ids else (ids[0] if ids else default))
        chosen = pick(layer, defaults.get('layer', 'outlines'))
        chosen_fills = pick(fills_layer, defaults.get('fills_layer', 'fills'))
        aspect = None
        try:
            lays = {'handfill': [chosen_fills], 'both': [chosen_fills, chosen],
                    'cross': [chosen_fills]}.get(mode, [chosen])
            aspect = await run_in_threadpool(_run, _aspect, path, *lays)
        except HTTPException:
            pass
        return {'layers': layers, 'layer': chosen, 'fills_layer': chosen_fills, 'aspect': aspect}
    finally:
        os.unlink(path)


@app.post('/api/convert')
async def api_convert(file: UploadFile = File(...), options: str = Form('{}')):
    try:
        raw = json.loads(options)
        assert isinstance(raw, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, 'options должен быть JSON-объектом')
    opts = clean_options(raw)
    path = await _save_upload(file)
    try:
        async with _jobs:
            res = await run_in_threadpool(_run, svg2pes.convert, path, **opts)
        ppmm = res.get('ppmm') or opts.get('ppmm', svg2pes.default_options()['ppmm'])
        kinds, idx, xs, ys = [], {}, [], []
        for x, y, k in res['stitch_pts']:
            if k not in idx:
                idx[k] = len(kinds); kinds.append(k)
            xs.append(round(float(x), 2)); ys.append(round(float(y), 2))
        h, w = res['mask'].shape
        path_json = {'x': xs, 'y': ys, 'k': [idx[k] for _, _, k in res['stitch_pts']], 'kinds': kinds}
        if 'thread_idx' in res:                  # colour mode: thread per point + palette
            path_json['c'] = [int(t) for t in res['thread_idx']]
            path_json['palette'] = res['palette']
        return JSONResponse({
            'pes': base64.b64encode(res['pes']).decode(),
            'stats': _jsonable(res['stats']),
            'options': opts,
            'path': path_json,
            'canvas_mm': [w / ppmm, h / ppmm],
            'mask': _rgb_png(res['rgb'], ppmm) if 'rgb' in res else _mask_png(res['mask'], ppmm),
        })
    finally:
        os.unlink(path)


@app.get('/')
def index():
    return FileResponse(STATIC / 'index.html')


app.mount('/static', StaticFiles(directory=STATIC), name='static')
