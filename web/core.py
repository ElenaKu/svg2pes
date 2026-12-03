"""
Framework-free core of the svg2pes web interface.

Used by two front ends that share web/static/index.html:
  * web/app.py      FastAPI server (conversion on the server)
  * web/static/worker.js   Pyodide in the browser (GitHub Pages, no server)

Errors meant for the user are raised as UserError(status, message).
"""
import argparse
import base64
import io
import os
import sys
import xml.etree.ElementTree as ET

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import svg2pes  # noqa: E402
import handfill  # noqa: E402

LIMITS = {'size_mm': 300.0, 'ppmm': 30.0}


class UserError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# options that are internal to the CLI and never shown in the form
HIDDEN = {'help', 'input', 'output', 'preview', 'no_preview'}
# shown at the top of the form, in this order; everything else goes to "advanced"
PRIMARY = ['mode', 'layer', 'fills_layer', 'size', 'line', 'fill', 'colors', 'hand_style', 'angle',
           'bridge', 'stitch']
# options used by both modes; handfill options come from handfill.OPTION_DESTS,
# everything else belongs to the outlines mode (the form hides the other mode's fields)
SHARED = {'mode', 'size', 'ppmm'}
# Russian names for choice values
CHOICE_LABELS = {
    'mode': {'outlines': 'контуры: бегущий стежок по слою outlines',
             'handfill': 'цветная ручная заливка из слоя fills',
             'both': 'заливка и обводка: сначала цвета, потом контуры сверху'},
    'hand_style': {'hatch': 'штриховка: редкие ряды, лёгкая',
                   'longshort': '«длинный-короткий», как ручная',
                   'satin': 'ручная гладь, плотнее'},
    'fill': {'none': 'нет, только контуры', 'auto': 'авто: гладь или татами',
             'satin': 'гладь (сатин)', 'tatami': 'татами',
             'contour': 'контурная (повторяет форму)', 'spiral': 'спираль', 'waves': 'волны',
             'grid': 'сетка', 'circles': 'круги', 'light': 'лёгкая редкая', 'applique': 'аппликация'},
    'line': {'run': 'бегущий стежок', 'triple': 'тройной стежок', 'satin': 'узкая гладь',
             'satin-var': 'гладь переменной ширины', 'filigree': 'филигрань: редкая гладь, как в завитках','zigzag': 'зигзаг', 'feather': 'ёлочка',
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
    'pearl': ('Жемчужины до, мм', 'Маленькие круглые точки до этого диаметра шьются звёздочкой, а не обводкой. 0: выключить'),
    'passes': ('Проходов по линии', '1: по возможности один раз, повтор только где нужен для маршрута. '
               '2: как редворк, каждая линия ровно дважды в те же проколы, все линии одинаково жирные'),
    'line_width': ('Ширина линии, мм', 'Для глади, зигзага и декоративных строчек'),
    'deco_step': ('Шаг узора, мм', 'Для зигзага, ёлочки, петельного и волны'),
    'pattern_spacing': ('Шаг узорной заливки, мм', 'Расстояние между линиями волн, сетки, кругов и лёгкой заливки'),
    'applique_min': ('Аппликация от, мм²', 'Меньшие области шьются гладью'),
    'no_underlay': ('Без подстилающего слоя', 'Не шить подкладку под гладь и татами'),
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
                        modes=None if a.dest in SHARED else
                        (['both'] if a.dest == 'outline_color' else
                         ['handfill', 'both'] if a.dest in handfill.OPTION_DESTS else
                         ['outlines', 'both'])))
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
                # the form sends select values as strings; match int choices too
                c = [c for c in o['choices'] if str(c) == str(v)]
                if not c:
                    raise ValueError
                v = c[0]
            else:
                v = str(v)[:200]
        except (TypeError, ValueError):
            raise UserError(400, f'Неверное значение параметра «{o["label"]}»: {v!r}')
        opts[k] = v
    if 'size' in opts and not 5 <= opts['size'] <= LIMITS['size_mm']:
        raise UserError(400, f'Размер должен быть от 5 до {LIMITS['size_mm']:g} мм')
    if 'ppmm' in opts and not 5 <= opts['ppmm'] <= LIMITS['ppmm']:
        raise UserError(400, f'Разрешение должно быть от 5 до {LIMITS['ppmm']:g} пикс/мм')
    if 'stitch' in opts and opts['stitch'] < 0.5:
        raise UserError(400, 'Стежок не может быть короче 0,5 мм')
    return opts


# ---------------------------------------------------------------------------
# conversion steps
# ---------------------------------------------------------------------------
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


def run(func, *a, **kw):
    """call a converter step, turning its failures into UserError"""
    try:
        return func(*a, **kw)
    except SystemExit as e:              # svg2pes reports bad input with SystemExit
        msg = str(e)
        if 'not found or empty' in msg:
            msg = f'Слой «{msg.split(chr(34))[1]}» не найден или пуст. Выберите другой слой.'
        raise UserError(422, msg or 'Не удалось прочитать SVG')
    except ET.ParseError as e:
        raise UserError(422, f'SVG повреждён: {e}')
    except UserError:
        raise
    except MemoryError:
        raise UserError(422, 'Слишком большой размер или разрешение')
    except Exception as e:  # noqa: BLE001 - show the reason to the user
        raise UserError(422, f'Ошибка конвертации: {type(e).__name__}: {e}')


def inspect(path, layer='', fills_layer='', mode='outlines'):
    """layers of the SVG, the layers to preselect and the design aspect ratio"""
    layers = run(_layers, path)
    ids = [l['id'] for l in layers]
    defaults = svg2pes.default_options()

    def pick(want, default):
        return want if want in ids else (default if default in ids else (ids[0] if ids else default))
    chosen = pick(layer, defaults.get('layer', 'outlines'))
    chosen_fills = pick(fills_layer, defaults.get('fills_layer', 'fills'))
    aspect = None
    try:
        lays = {'handfill': [chosen_fills], 'both': [chosen_fills, chosen]}.get(mode, [chosen])
        aspect = run(_aspect, path, *lays)
    except UserError:
        pass
    return {'layers': layers, 'layer': chosen, 'fills_layer': chosen_fills, 'aspect': aspect}


def convert(path, opts):
    """run the converter with cleaned options; JSON-ready result for the page"""
    res = run(svg2pes.convert, path, **opts)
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
    return {
        'pes': base64.b64encode(res['pes']).decode(),
        'stats': _jsonable(res['stats']),
        'options': opts,
        'path': path_json,
        'canvas_mm': [w / ppmm, h / ppmm],
        'mask': _rgb_png(res['rgb'], ppmm) if 'rgb' in res else _mask_png(res['mask'], ppmm),
    }
