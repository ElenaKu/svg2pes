"""
Creative Fabrica listing pack: one design in the hoop sizes and machine formats you
choose, with everything the product page needs, in one ZIP.

    python svg2pes.py rose.svg --style painted --cf-pack 4x4,5x7 --cf-formats pes,dst,jef

For every hoop the design is converted again at the size that fills that hoop (as
--fit-hoop does), so the stitches are made for that size, not scaled. The pack is four
files, each ready to upload as it is:

    016_v01.zip                the embroidery files only: 016_v01_4x4.pes, 016_v01_4x4.dst, ...
    016_v01_preview.jpg        the product picture, 1200 x 800 (3:2): the design and, beside it,
                               every size in inches and mm with its stitch count
    016_v01_sewing_info.pdf    the "sewing machine PDF": per size its width and height (in and mm),
                               stitch count, an image of the stitching, colours, colour order and
                               stitch lengths
    016_v01_listing.txt        title, description (sizes, stitch counts, colours, formats), tags

The name is the design number from the file name (--cf-name or the site's field to choose another).

Creative Fabrica guidelines (help.creativefabrica.com, checked 2026-12): product images 3:2,
1200 x 800 recommended, accurate, no prices; embroidery files are uploaded directly, not zipped;
one sewing PDF with sizing, total stitch count and an image overview (number of colours and
min/max stitch length optional); the site lists file formats and sizes on the page itself.

The preview images use realistic.render() (embroidered look on fabric) when that module is
present, else a plain thread drawing of the stitch path.
"""
import io
import math
import os
import re
import zipfile

import numpy as np
import pyembroidery as pe
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import hooping
import pesio

IMG_W, IMG_H = 1200, 800
FABRIC = (243, 240, 234)          # realistic.FABRICS['white']
INK = (60, 52, 58)
MUTED = (120, 112, 118)
ACCENT = (194, 24, 91)
DEFAULT_HOOPS = ['4x4', '5x7']
DEFAULT_FORMATS = ['pes', 'dst', 'jef', 'exp', 'vp3', 'xxx']
MARGIN = hooping.FIT_MARGIN
GENERIC = re.compile(r'(thread|colou?r)\s*\d+', re.I)   # a name that says nothing

# what each mode looks like, for the description
MODE_WORDS = {
    'outlines': 'a running-stitch line drawing (light, quick to sew)',
    'handfill': 'soft hand-embroidery style colour fill',
    'both': 'hand-embroidery style colour fill with an outline on top',
    'cross': 'machine cross stitch',
    'cross-outline': 'machine cross stitch with a backstitch outline',
    'cross-lines': 'lines of tiny cross stitches',
    'crewel': 'crewel embroidery: long-and-short stitches, French knots and stem-stitch outlines',
    'jacobean': 'Jacobean-style embroidery with a different filling stitch in every colour',
    'lace': 'free-standing style lace: a light diamond net with a corded border and pearls',
}


OPTION_DESTS = ('cf_pack', 'cf_formats', 'cf_name', 'cf_title')    # command line only, not converter options


def add_arguments(ap):
    g = ap.add_argument_group('Creative Fabrica listing pack')
    g.add_argument('--cf-pack', metavar='HOOPS', default=None,
                   help='make a Creative Fabrica listing pack (ZIP) instead of one file: the design fitted to each '
                        'of these hoops, comma separated (4x4,5x7,6x10,8x8,8x12 or fields in mm like 100x130), '
                        'in every --cf-formats format, with 1200x800 preview images, a sewing information PDF '
                        'and the listing text')
    g.add_argument('--cf-formats', metavar='FORMATS', default=','.join(DEFAULT_FORMATS),
                   help='--cf-pack: file formats, comma separated (default %(default)s; also pec)')
    g.add_argument('--cf-name', default=None,
                   help='--cf-pack: file name of the pack; the files are <name>_4x4.pes and so on (default: the '
                        'design number from the input name, e.g. 016_v01 for popval_016_..._v01_....svg)')
    g.add_argument('--cf-title', default=None,
                   help='--cf-pack: product title (default: made from the file name)')


def run_cli(args, options):
    """command line --cf-pack: write the pack's files into <name>_creative_fabrica/ next to the input
    (or into the folder given as output)"""
    import svg2pes
    style = getattr(args, 'style', None)
    style_name = None
    if style:
        import presets
        style_name = next((s['name'] for s in presets.STYLES if s['id'] == style), None)
    try:
        res = build(args.input, options, hoops=[h for h in args.cf_pack.split(',') if h.strip()],
                    formats=[f.strip() for f in args.cf_formats.split(',') if f.strip()],
                    name=args.cf_name, title=args.cf_title,
                    style_name=style_name, convert=svg2pes.convert,
                    progress=lambda what, i, n: print(f'Creative Fabrica pack: {what} ({i + 1}/{n + 1})'))
    except ValueError as e:
        raise SystemExit(str(e))
    out = args.output or os.path.join(os.path.dirname(os.path.abspath(args.input)), res['name'] + '_creative_fabrica')
    os.makedirs(out, exist_ok=True)
    for fname, data in res['files'].items():
        with open(os.path.join(out, fname), 'wb') as f:
            f.write(data)
    for s in res['sizes']:
        print(f'  {s["label"]} hoop: {size_text(s["w_mm"], s["h_mm"])}, {s["stitches"]:,} stitches, {s["colours"]} colours')
    print(f'Creative Fabrica pack in {out}: ' + ', '.join(res['files']))
    return out


# ----------------------------------------------------------------------------
# sizes
# ----------------------------------------------------------------------------
def hoop_label(hoop):
    """'4x4' -> '4x4"' ; '100x130' -> '100x130 mm'"""
    t = str(hoop).strip().lower().replace('×', 'x').replace('"', '')
    return f'{t}"' if t in hooping.HOOPS else f'{t.replace("mm", "")} mm'


def hoop_tag(hoop):
    """file-name part for a hoop: 4x4 or 100x130mm"""
    t = str(hoop).strip().lower().replace('×', 'x').replace('"', '').replace(' ', '')
    return t if t in hooping.HOOPS else t.replace('mm', '') + 'mm'


def inches(mm):
    return mm / 25.4


def size_text(w, h):
    return f'{inches(w):.2f} x {inches(h):.2f} in ({w:.0f} x {h:.0f} mm)'


def fits(bbox, field, slack=0.6):
    """(w, h) mm fits the hoop field with MARGIN free on every side, either way round"""
    w, h = sorted(bbox, reverse=True)
    fl, fs = sorted(field, reverse=True)
    return w <= fl - 2 * MARGIN + slack and h <= fs - 2 * MARGIN + slack


def fitted_size(size, bbox, field):
    """the --size (longest side, mm) that makes a design measuring bbox at size fill field"""
    w, h = sorted((max(bbox[0], 0.1), max(bbox[1], 0.1)), reverse=True)
    fl, fs = sorted(field, reverse=True)
    k = min((fl - 2 * MARGIN) / w, (fs - 2 * MARGIN) / h)
    return size * k


# ----------------------------------------------------------------------------
# reading a PES back
# ----------------------------------------------------------------------------
def pes_info(pes):
    """everything the pack shows about one PES: size, stitch count, colours in sewing
    order (with thread names), trims, stitch lengths, and the stitch path per colour"""
    pat = pe.read_pes(io.BytesIO(pes))
    x0, y0, x1, y1 = pat.bounds()
    blocks, cur, col = [], [], 0
    per_col = {}
    seg, prev = [], None
    trims = changes = 0
    for x, y, c in pat.stitches:
        cmd = c & pe.COMMAND_MASK
        if cmd == pe.COLOR_CHANGE:
            if cur:
                blocks.append((col, cur))
            cur, prev = [], None
            col += 1; changes += 1
            continue
        if cmd == pe.TRIM:
            trims += 1
            if cur:
                blocks.append((col, cur))
            cur, prev = [], None
            continue
        if cmd == pe.END:
            break
        if cmd == pe.JUMP:
            if cur:
                blocks.append((col, cur))
            cur, prev = [], None
            continue
        if cmd != pe.STITCH:
            continue
        p = ((x - x0) / 10.0, (y - y0) / 10.0)
        if prev is not None:
            d = math.hypot(p[0] - prev[0], p[1] - prev[1])
            if d > 0.05:
                seg.append(d)
        cur.append(p)
        per_col[col] = per_col.get(col, 0) + 1
        prev = p
    if cur:
        blocks.append((col, cur))
    ncol = max(len(pat.threadlist), col + 1)
    threads = []
    for i in range(ncol):
        t = pat.threadlist[i] if i < len(pat.threadlist) else pe.EmbThread('#000000')
        rgb = (t.get_red(), t.get_green(), t.get_blue())
        brand = t.brand or ''
        chart = t.chart or ''
        num = t.catalog_number or ''
        name = t.description or ''
        thread = ' '.join(v for v in (brand, chart, num) if v).strip()
        threads.append(dict(n=i + 1, rgb=rgb, hex='#%02x%02x%02x' % rgb, name=name, thread=thread,
                            short=' '.join(v for v in (brand, num) if v).strip(),
                            stitches=per_col.get(i, 0)))
    seg = np.array(seg) if seg else np.array([0.0])
    # thread colours, not counting the same colour sewn again later
    unique = len({t['hex'] for t in threads if t['stitches']})
    return dict(w=(x1 - x0) / 10.0, h=(y1 - y0) / 10.0, stitches=sum(per_col.values()),
                threads=threads, colours=unique, stops=ncol, trims=trims, changes=changes,
                min_len=float(seg.min()), max_len=float(seg.max()), blocks=blocks)


# ----------------------------------------------------------------------------
# pictures
# ----------------------------------------------------------------------------
def _font(size, bold=False):
    for name in (('DejaVuSans-Bold.ttf', 'arialbd.ttf') if bold else ('DejaVuSans.ttf', 'arial.ttf')):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size)
    except TypeError:                       # Pillow < 10.1
        return ImageFont.load_default()


def _realistic():
    """the realistic renderer (realistic.py), or None"""
    try:
        import realistic
        return realistic
    except ImportError:
        return None


def _fabric(w, h, colour=FABRIC, seed=3, ppmm=8.0):
    """plain-weave fabric: the colour with a thread texture"""
    rl = _realistic()
    if rl is not None and hasattr(rl, '_fabric'):
        try:
            return rl._fabric(w, h, colour, ppmm)
        except Exception:  # noqa: BLE001 - then the plain texture below
            pass
    rng = np.random.default_rng(seed)
    base = np.empty((h, w, 3), np.float32)
    base[:] = colour
    yy, xx = np.mgrid[0:h, 0:w]
    weave = (np.sin(xx * 1.9) * np.sin(yy * 1.9)) * 2.2
    noise = rng.normal(0, 2.0, (h, w))
    base += (weave + noise)[..., None]
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))


def _shade(rgb, k):
    return tuple(int(max(0, min(255, c * k))) for c in rgb)


def draw_design(info, px_per_mm, pes=None, fabric=FABRIC):
    """the stitched design as an RGBA image (transparent around it), px_per_mm pixels per mm"""
    rl = _realistic()
    if rl is not None and pes is not None:                 # the embroidered look on fabric
        m = 6.0 / px_per_mm                                # 6 px of fabric around it
        side = int(round((max(info['w'], info['h']) + 2 * m) * px_per_mm))
        img = rl.render(pes, size_px=max(8, side), fabric='#%02x%02x%02x' % fabric, margin_mm=m).convert('RGB')
        # cut the stitches (and their shadows) out of the picture's own fabric, so they sit on the
        # page's fabric without a visible patch: alpha from the difference to bare fabric
        try:
            ppmm = side / (max(info['w'], info['h']) + 2 * m)
            bare = np.asarray(rl._fabric(img.width, img.height, fabric, ppmm), np.float32)
            diff = np.abs(np.asarray(img, np.float32) - bare).max(-1)
            alpha = Image.fromarray(np.clip((diff - 5) * 255 / 24, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.7))
            img = img.convert('RGBA')
            img.putalpha(alpha)
        except Exception:  # noqa: BLE001 - realistic.py without _fabric: the picture as it is
            img = img.convert('RGBA')
        return img
    ss = 3                                                 # supersampling
    s = px_per_mm * ss
    pad = 6 * ss
    W, H = int(info['w'] * s) + 2 * pad, int(info['h'] * s) + 2 * pad
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    shadow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d, ds = ImageDraw.Draw(img), ImageDraw.Draw(shadow)
    lw = max(1, int(round(0.38 * s)))                     # thread about 0.38 mm wide
    off = max(1, int(round(0.12 * s)))
    for col, pts in info['blocks']:
        if len(pts) < 2:
            continue
        rgb = info['threads'][col]['rgb']
        xy = [(pad + x * s, pad + y * s) for x, y in pts]
        ds.line([(x + off, y + off) for x, y in xy], fill=(0, 0, 0, 90), width=lw + off)
        d.line(xy, fill=_shade(rgb, 0.82) + (255,), width=lw + 1)
        d.line(xy, fill=rgb + (255,), width=max(1, lw - 1))
        hi = _shade(rgb, 1.18)
        d.line([(x - off * 0.5, y - off * 0.5) for x, y in xy], fill=hi + (110,), width=max(1, lw // 3))
    shadow = shadow.filter(ImageFilter.GaussianBlur(off))
    out = Image.alpha_composite(shadow, img)
    return out.resize((W // ss, H // ss), Image.LANCZOS)


def _paste_centre(canvas, img, box):
    """img scaled down to fit box (x0, y0, x1, y1) if needed, centred in it"""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    k = min(1.0, bw / img.width, bh / img.height)
    if k < 1.0:
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    x, y = x0 + (bw - img.width) // 2, y0 + (bh - img.height) // 2
    canvas.paste(img, (x, y), img)
    return (x, y, x + img.width, y + img.height)


def _text_c(d, xy, text, font, fill):
    l, t, r, b = d.textbbox((0, 0), text, font=font)
    d.text((xy[0] - (r - l) / 2, xy[1]), text, font=font, fill=fill)


def preview_image(sizes, title):
    """the product picture, one file: the design large on fabric, and beside it every size
    (hoop, inches, mm, stitches) and the number of colours"""
    big = sizes[-1]
    info = big['info']
    left = (30, 30, 730, IMG_H - 30)
    k = min((left[2] - left[0] - 30) / info['w'], (left[3] - left[1] - 30) / info['h'])
    img = _fabric(IMG_W, IMG_H, ppmm=k).convert('RGBA')
    d = ImageDraw.Draw(img)
    _paste_centre(img, draw_design(info, k, big['pes']), left)
    x0, right = 760, IMG_W - 30
    avail = right - x0

    def fit(text, size, bold=False, smallest=14):
        f = _font(size, bold)
        while d.textlength(text, font=f) > avail and size > smallest:
            size -= 1
            f = _font(size, bold)
        return f

    # the title, in up to two lines
    words, lines_, cur = title.split(), [], ''
    ft = _font(40, True)
    for w in words:
        t = (cur + ' ' + w).strip()
        if d.textlength(t, font=ft) <= avail or not cur:
            cur = t
        else:
            lines_.append(cur); cur = w
    lines_.append(cur)
    lines_ = lines_[:2]
    y = 60
    for ln in lines_:
        f = fit(ln, 40, True, 24)
        d.text((x0, y), ln, font=f, fill=INK)
        y += f.size + 8 if hasattr(f, 'size') else 48
    y += 14
    d.line((x0, y, right, y), fill=(210, 200, 206), width=2)
    y += 22
    # every size: the more sizes, the smaller the rows
    n = len(sizes)
    room = IMG_H - 130 - y                       # the palette goes below the sizes
    row = min(150, room / max(n, 1))
    f1s = int(max(18, min(32, row * 0.30)))
    f2s = int(max(14, min(24, row * 0.22)))
    for s in sizes:
        inf = s['info']
        f1 = fit(hoop_label(s['hoop']) + ' hoop', f1s, True)
        f2 = fit(f'{inches(inf["w"]):.2f} x {inches(inf["h"]):.2f} in  ({inf["w"]:.0f} x {inf["h"]:.0f} mm)', f2s)
        d.text((x0, y), hoop_label(s['hoop']) + ' hoop', font=f1, fill=ACCENT)
        y1 = y + f1s + 6
        d.text((x0, y1), f'{inches(inf["w"]):.2f} x {inches(inf["h"]):.2f} in  ({inf["w"]:.0f} x {inf["h"]:.0f} mm)',
               font=f2, fill=INK)
        d.text((x0, y1 + f2s + 4), f'{inf["stitches"]:,} stitches', font=_font(f2s), fill=MUTED)
        y += row
    # the thread palette: one swatch per colour, in sewing order (a colour sewn again counts once)
    pal, seen = [], set()
    for t in big['info']['threads']:
        if t['stitches'] and t['hex'] not in seen:
            seen.add(t['hex']); pal.append(t['rgb'])
    gap = 8
    per_row = max(1, min(len(pal), 10))
    sw = int(min(52, (avail - gap * (per_row - 1)) / per_row))
    nrows = -(-len(pal) // per_row)
    y0 = IMG_H - 40 - nrows * sw - (nrows - 1) * gap
    for i, rgb in enumerate(pal):
        x = x0 + (i % per_row) * (sw + gap)
        yy = y0 + (i // per_row) * (sw + gap)
        d.rounded_rectangle((x + 2, yy + 3, x + sw + 2, yy + sw + 3), radius=max(3, sw // 6), fill=(0, 0, 0, 40))
        d.rounded_rectangle((x, yy, x + sw, yy + sw), radius=max(3, sw // 6), fill=rgb, outline=_shade(rgb, 0.7), width=2)
    return img.convert('RGB')


def jpeg(img, quality=92):
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=quality, optimize=True)
    return buf.getvalue()


# ----------------------------------------------------------------------------
# a small PDF writer: Helvetica text, filled rectangles and JPEG pictures
# ----------------------------------------------------------------------------
class PDF:
    W, H = 612.0, 792.0                  # US Letter, points

    def __init__(self):
        self.pages = []                   # (content ops, [image ids])
        self.images = []                  # (jpeg bytes, w, h)
        self.ops = None

    def page(self):
        self.ops, self.imgs = [], []
        self.pages.append((self.ops, self.imgs))

    @staticmethod
    def _esc(s):
        s = s.encode('latin-1', 'replace').decode('latin-1')
        return s.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')

    def text(self, x, y, s, size=11, bold=False, rgb=INK):
        """y from the top of the page"""
        r, g, b = (c / 255 for c in rgb)
        self.ops.append(f'BT /{"F2" if bold else "F1"} {size} Tf {r:.3f} {g:.3f} {b:.3f} rg '
                        f'{x:.1f} {self.H - y - size:.1f} Td ({self._esc(s)}) Tj ET')

    def rect(self, x, y, w, h, rgb, stroke=None):
        r, g, b = (c / 255 for c in rgb)
        op = f'{r:.3f} {g:.3f} {b:.3f} rg {x:.1f} {self.H - y - h:.1f} {w:.1f} {h:.1f} re f'
        if stroke:
            sr, sg, sb = (c / 255 for c in stroke)
            op = (f'{sr:.3f} {sg:.3f} {sb:.3f} RG 0.5 w {r:.3f} {g:.3f} {b:.3f} rg '
                  f'{x:.1f} {self.H - y - h:.1f} {w:.1f} {h:.1f} re B')
        self.ops.append(op)

    def line(self, x0, y0, x1, y1, rgb=(220, 214, 218), w=0.7):
        r, g, b = (c / 255 for c in rgb)
        self.ops.append(f'{r:.3f} {g:.3f} {b:.3f} RG {w} w {x0:.1f} {self.H - y0:.1f} m {x1:.1f} {self.H - y1:.1f} l S')

    def image(self, img, x, y, w, h):
        """a PIL image drawn in the box (points, y from the top)"""
        rgb = img.convert('RGB')
        self.images.append((jpeg(rgb, 90), rgb.width, rgb.height))
        i = len(self.images)
        self.imgs.append(i)
        self.ops.append(f'q {w:.1f} 0 0 {h:.1f} {x:.1f} {self.H - y - h:.1f} cm /Im{i} Do Q')

    def bytes(self):
        objs = []                                         # object bodies, numbered from 1

        def add(body):
            objs.append(body)
            return len(objs)

        f1 = add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>')
        f2 = add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>')
        img_ids = []
        for data, w, h in self.images:
            img_ids.append(add(b'<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB '
                               b'/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n' % (w, h, len(data))
                               + data + b'\nendstream'))
        pages_id = len(objs) + 1 + 2 * len(self.pages)    # after every page and its contents
        kids = []
        for ops, imgs in self.pages:
            content = '\n'.join(ops).encode('latin-1', 'replace')
            cid = add(b'<< /Length %d >>\nstream\n' % len(content) + content + b'\nendstream')
            xo = ' '.join(f'/Im{i} {img_ids[i - 1]} 0 R' for i in imgs)
            kids.append(add((f'<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {self.W:.0f} {self.H:.0f}] '
                             f'/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> /XObject << {xo} >> >> '
                             f'/Contents {cid} 0 R >>').encode()))
        add(f'<< /Type /Pages /Kids [{" ".join(f"{k} 0 R" for k in kids)}] /Count {len(kids)} >>'.encode())
        cat = add(f'<< /Type /Catalog /Pages {pages_id} 0 R >>'.encode())
        out = io.BytesIO()
        out.write(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
        offs = []
        for i, body in enumerate(objs, 1):
            offs.append(out.tell())
            out.write(b'%d 0 obj\n' % i + body + b'\nendobj\n')
        xref = out.tell()
        out.write(b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1))
        for o in offs:
            out.write(b'%010d 00000 n \n' % o)
        out.write(b'trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, cat, xref))
        return out.getvalue()


def sewing_pdf(title, sizes, formats):
    """the sewing information PDF: one page per size"""
    pdf = PDF()
    for s in sizes:
        inf = s['info']
        pdf.page()
        pdf.rect(0, 0, pdf.W, 6, ACCENT)
        pdf.text(40, 34, title, 22, True)
        pdf.text(40, 64, f'{hoop_label(s["hoop"])} hoop  -  {s["file"]}.*', 12, False, MUTED)
        # the facts
        facts = [('Size', size_text(inf['w'], inf['h'])),
                 ('Stitches', f'{inf["stitches"]:,}'),
                 ('Colours', f'{inf["colours"]} ({inf["stops"]} colour stops)'),
                 ('Trims', str(inf['trims'])),
                 ('Stitch length', f'{inf["min_len"]:.1f} - {inf["max_len"]:.1f} mm'),
                 ('Formats', ', '.join(f.upper() for f in formats))]
        y = 96
        for k, v in facts:
            pdf.text(40, y, k, 11, True)
            pdf.text(130, y, v, 11)
            y += 18
        # the stitching
        box_y, box_h, box_w = y + 14, 330, pdf.W - 80
        pdf.rect(40, box_y, box_w, box_h, FABRIC)
        k = min((box_w - 30) / inf['w'], (box_h - 30) / inf['h'])
        art = draw_design(inf, min(k * 3, 16), s['pes'])           # pixels per mm, then points
        aw, ah = art.width / min(k * 3, 16) * k, art.height / min(k * 3, 16) * k
        flat = Image.new('RGB', art.size, FABRIC)
        flat.paste(art, (0, 0), art)
        pdf.image(flat, 40 + (box_w - aw) / 2, box_y + (box_h - ah) / 2, aw, ah)
        # colour order
        y = box_y + box_h + 22
        pdf.text(40, y, 'Colour order', 13, True)
        y += 22
        branded = any(t['thread'] for t in inf['threads'])
        cx = 330 if branded else 76                         # the colour column
        if branded:
            pdf.text(76, y, 'Thread', 9, True, MUTED)
        pdf.text(cx, y, 'Colour', 9, True, MUTED)
        pdf.text(500, y, 'Stitches', 9, True, MUTED)
        y += 14
        rows = inf['threads']
        rh = 16 if len(rows) <= 14 else max(9, (pdf.H - y - 40) / len(rows))
        fs = 10 if rh >= 14 else 7
        for t in rows:
            if y > pdf.H - 30:
                break
            pdf.text(40, y + 1, f'{t["n"]}.', fs, True)
            pdf.rect(56, y, 14, min(11, rh - 2), t['rgb'], stroke=_shade(t['rgb'], 0.7))
            if branded:
                pdf.text(76, y + 1, t['thread'] or '-', fs)
            nm = '' if GENERIC.fullmatch(t['name'] or '') else t['name']
            pdf.text(cx, y + 1, (nm + '  ' if nm else '') + t['hex'].upper(), fs)
            pdf.text(500, y + 1, f'{t["stitches"]:,}', fs)
            y += rh
        pdf.text(40, pdf.H - 24, 'Test-stitch on scrap fabric with the stabilizer you will use before sewing on your project.',
                 8, False, MUTED)
    return pdf.bytes()


# ----------------------------------------------------------------------------
# texts
# ----------------------------------------------------------------------------
def nice_title(name):
    """'popval_016_rose_v01' -> 'Rose'"""
    words = [w for w in re.split(r'[_\-\s]+', os.path.splitext(os.path.basename(name))[0]) if w]
    words = [w for w in words if not re.fullmatch(r'(v\d+|\d+|seed|popval|final|copy|lineart|svg)', w, re.I)]
    return ' '.join(w.capitalize() for w in words) or 'Embroidery Design'


def listing_text(title, sizes, formats, mode, style_name=None):
    look = MODE_WORDS.get(mode, 'machine embroidery')
    first = sizes[0]['info']
    threads = [t for t in first['threads'] if t['stitches']]
    brands = sorted({t['thread'].rsplit(' ', 1)[0] for t in threads if t['thread']})
    lines = ['TITLE', title, '',
             'DESCRIPTION',
             f'{title}: a machine embroidery design in {look}.'
             + (f' Style: {style_name}.' if style_name else ''),
             '',
             f'Included: {len(sizes)} size{"s" if len(sizes) > 1 else ""}, '
             f'{len(formats)} format{"s" if len(formats) > 1 else ""}, and a sewing information PDF '
             'with the colour order for every size.',
             '',
             'Sizes:']
    for s in sizes:
        inf = s['info']
        lines.append(f'- {hoop_label(s["hoop"])} hoop: {size_text(inf["w"], inf["h"])}, {inf["stitches"]:,} stitches')
    lines += ['',
              f'Colours: {first["colours"]} ({first["stops"]} colour stops)'
              + (f', threads matched to {", ".join(brands)}' if brands else '') + '.',
              f'Formats: {", ".join(f.upper() for f in formats)}.',
              '',
              'Please test-stitch on a scrap of the fabric and stabilizer you will use. Colours on screen may '
              'differ from real threads.',
              '',
              'TAGS']
    tags = [w.lower() for w in title.split()] + ['machine embroidery', 'embroidery design', 'embroidery file']
    tags += {'cross': ['cross stitch'], 'cross-outline': ['cross stitch'], 'cross-lines': ['cross stitch'],
             'outlines': ['line art', 'redwork'], 'lace': ['lace'], 'crewel': ['crewel'],
             'jacobean': ['jacobean'], 'handfill': ['hand embroidery look'], 'both': ['hand embroidery look']
             }.get(mode, [])
    tags += [f'{hoop_label(s["hoop"]).replace(chr(34), "")} hoop' for s in sizes]
    seen, out = set(), []
    for t in tags:
        if t not in seen:
            seen.add(t); out.append(t)
    lines.append(', '.join(out))
    lines += ['', 'NOTE',
              'Creative Fabrica adds the formats and the sizes to the product page from your uploaded files, and its '
              'embroidery guideline asks not to repeat them by hand: if a reviewer asks, delete the "Sizes" list '
              '(keep the stitch counts in a sentence) and the "Formats" line.']
    return '\r\n'.join(lines) + '\r\n'


# ----------------------------------------------------------------------------
# the pack
# ----------------------------------------------------------------------------
def convert_for_hoops(path, options, hoops, convert, progress=None):
    """[{hoop, size, pes, info}] one conversion per hoop, each filling its hoop.
    convert(path, **options) -> result with 'pes' (svg2pes.convert)."""
    opts = dict(options)
    if opts.get('hoopings') or opts.get('tiles'):
        raise ValueError('A Creative Fabrica pack is made of single-hoop designs: '
                         'switch off several hoopings / separate squares')
    size = float(opts.pop('size', None) or 95.0)
    probe = None                                     # (size, bbox) of the last conversion
    out = []
    for i, hoop in enumerate(hoops):
        field = hooping.parse_hoop(hoop)
        if progress:
            progress(f'{hoop_label(hoop)} hoop', i, len(hoops))
        if probe is None:
            res = convert(path, size=size, **opts)
            inf = pes_info(res['pes'])
            probe = (size, (inf['w'], inf['h']))
        s = fitted_size(probe[0], probe[1], field)
        res = None
        for _ in range(3):                           # stitches spread a little differently per size
            res = convert(path, size=s, **opts)
            inf = pes_info(res['pes'])
            probe = (s, (inf['w'], inf['h']))
            if fits((inf['w'], inf['h']), field):
                break
            s = fitted_size(s, (inf['w'], inf['h']), field) * 0.995
        out.append(dict(hoop=hoop, size=s, pes=res['pes'], info=inf))
    return out


def default_name(path):
    """the file name of the pack: the design number from the file name, with its version
    ('popval_016_peonies_v01_seed_20430217.svg' -> '016_v01'), else the cleaned file name"""
    stem = os.path.splitext(os.path.basename(path))[0]
    num = re.search(r'(?:^|[_\-\s])(\d{1,6})(?=[_\-\s]|$)', stem)
    if num:
        ver = re.search(r'(?:^|[_\-\s])(v\d{1,3})(?=[_\-\s]|$)', stem, re.I)
        return num.group(1) + ('_' + ver.group(1).lower() if ver else '')
    return re.sub(r'[^\w.-]+', '_', stem)[:60].strip('_') or 'design'


def build(path, options, hoops=None, formats=None, name=None, title=None, style_name=None,
          convert=None, progress=None):
    """the whole pack, as separate files ready to upload:
       <name>.zip               the embroidery files only, <name>_<hoop>.<format>
       <name>_preview.jpg       the product picture (design and sizes)
       <name>_sewing_info.pdf   the sewing machine PDF
       <name>_listing.txt       title, description, tags
    Returns dict(files={file name: bytes} in that order, name, sizes=[...], listing, title)"""
    if convert is None:
        import svg2pes
        convert = svg2pes.convert
    hoops = [h for h in (hoops or DEFAULT_HOOPS) if str(h).strip()]
    formats = [f.lower() for f in (formats or DEFAULT_FORMATS)]
    bad = [f for f in formats if f not in pesio.FORMATS]
    if bad:
        raise ValueError(f'unknown format(s) {", ".join(bad)}: use {", ".join(pesio.FORMATS)}')
    if not hoops or not formats:
        raise ValueError('Choose at least one hoop size and one file format')
    for h in hoops:
        hooping.parse_hoop(h)
    base = re.sub(r'[^\w.-]+', '_', (name or '').strip())[:60].strip('_') or default_name(path)
    title = (title or '').strip() or nice_title(os.path.basename(path))
    sizes = convert_for_hoops(path, options, hoops, convert, progress)
    sizes.sort(key=lambda s: s['info']['w'] * s['info']['h'])
    for s in sizes:
        s['file'] = f'{base}_{hoop_tag(s["hoop"])}'
    mode = options.get('mode', 'outlines')
    if progress:
        progress('picture and PDF', len(hoops), len(hoops))
    listing = listing_text(title, sizes, formats, mode, style_name)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:      # only what the buyer downloads
        for s in sizes:
            for f in formats:
                z.writestr(f'{s["file"]}.{f}', pesio.export(s['pes'], f))
    files = {f'{base}.zip': buf.getvalue(),
             f'{base}_preview.jpg': jpeg(preview_image(sizes, title)),
             f'{base}_sewing_info.pdf': sewing_pdf(title, sizes, formats),
             f'{base}_listing.txt': listing.encode('utf-8')}
    summary = [dict(hoop=s['hoop'], label=hoop_label(s['hoop']), w_mm=round(s['info']['w'], 1),
                    h_mm=round(s['info']['h'], 1), w_in=round(inches(s['info']['w']), 2),
                    h_in=round(inches(s['info']['h']), 2), stitches=s['info']['stitches'],
                    colours=s['info']['colours'], file=s['file']) for s in sizes]
    return dict(files=files, name=base, sizes=summary, listing=listing, title=title)
