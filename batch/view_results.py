"""view_results.py - look through the results of cross_folder.bat in the browser and delete
the variants you do not like (used by view_results.bat).

    py batch/view_results.py FOLDER [--port 8765]

FOLDER is the folder with the SVG files that cross_folder.bat was run on. For every SVG
the page shows its result folder (drawing/preview/*.png) as a grid of previews, with
filters by style, number of colours and hoop. Deleting a variant moves its files from
every format folder (PES, DST, JEF, ... and preview) into drawing/_deleted/, so nothing is
lost: "Undo" puts the last deleted variant back, and you can empty _deleted by hand.

"CF" on a variant makes its Creative Fabrica listing pack (cfpack.py, as --cf-pack): the
drawing is converted again in the same style and colours for every chosen hoop and format,
with the preview picture, sewing PDF and listing text. The pack is saved in
drawing/creative_fabrica/<variant>/ and the page shows where (with a button to open the folder).
Tick the box on several variants and "Make CF packs" puts them all into ONE pack (cfpack.build_set:
every variant in every chosen hoop and format, drawing/creative_fabrica/<name>/ with pack.json),
or, if chosen, makes a separate pack of each.

Every card shows what its PES file holds: stitches, jumps, trims (red over MAX_TRIMS), thread colours
and size. The automatic check lights likely-good files green (good_limits: qc.py's sale limits with at
most MAX_TRIMS trims, no uncut jumps) and says what is wrong with the others; "Only good ones" filters.

Only this computer can open the page (it listens on 127.0.0.1). Close the window to stop.
"""
import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import socket
import sys
import threading
import time
import urllib.parse
import webbrowser
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DELETED = '_deleted'
CF_DIR = 'creative_fabrica'      # <drawing>/creative_fabrica/<variant>/: Creative Fabrica packs
CF_HOOPS = ['4x4', '5x7', '6x8', '6x10', '8x8']
PACK_JSON = 'pack.json'          # in a pack of several variants: which variants it holds
CF_PARALLEL = max(1, (os.cpu_count() or 2) // 2)   # packs made at the same time; the rest wait
MAX_TRIMS = 10                   # her rule: at most 10 trims per design
CF_DEFAULT_HOOPS = ['4x4', '5x7']
FABRICS = ['light', 'dark']
QC_PLACES = ('ready', 'review')
STYLE_NAMES = {'cross': 'Cross-stitch', 'cross-big': 'Big crosses', 'cross-small': 'Small crosses',
               'cross-outline': 'With outline', 'cross-lines': 'Lines of crosses',
               'cross-sale': 'For sale', 'cross-sale-outline': 'For sale, outline', 'cross-sale-half': 'For sale, half crosses', 'sketch': 'Sketch', 'sketch-tatami': 'Sketch, soft tatami', 'sketch-crosshatch': 'Sketch, cross-hatching',
               'botanical-sketch': 'Botanical sketch'}
TAG_RE = re.compile(r'^(?P<name>.+)_(?P<style>cross(?:-[a-z]+)*|sketch(?:-[a-z]+)*|botanical-sketch)(?:_(?P<colors>\d+)col)?(?:_(?P<shades>blend|nearest))?(?:_(?P<fabric>dark|fab[0-9a-f]{6}))?_(?P<hoop>\d+x\d+)$')


class Store:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.undo = []          # [(design, [(from, to), ...])]
        self.lock = threading.Lock()
        self.id = secrets.token_hex(8)   # tells this server from an older one left on the same port

    def design_dir(self, design):
        if not design or design in ('.', '..') or '/' in design or '\\' in design or design.startswith(DELETED):
            raise ValueError('bad design name')
        d = os.path.join(self.root, design)
        if not os.path.isdir(os.path.join(d, 'preview')):
            raise ValueError('no such design')
        return d

    @staticmethod
    def check_tag(tag):
        if not tag or '/' in tag or '\\' in tag or tag.startswith('.'):
            raise ValueError('bad variant name')
        return tag

    def listing(self):
        designs = []
        for entry in sorted(os.listdir(self.root), key=str.lower):
            prev = os.path.join(self.root, entry, 'preview')
            if entry.startswith(DELETED) or not os.path.isdir(prev):
                continue
            variants = []
            in_sets = packed_tags(os.path.join(self.root, entry, CF_DIR))
            for f in sorted(os.listdir(prev), key=str.lower):
                stem, ext = os.path.splitext(f)
                if ext.lower() != '.png':
                    continue
                m = TAG_RE.match(stem)
                variants.append(dict(tag=stem,
                                     style=m.group('style') if m else '',
                                     colors=int(m.group('colors')) if m and m.group('colors') else None,
                                     shades=(m.group('shades') or '') if m else '',
                                     hoop=m.group('hoop') if m else '',
                                     fabric=fabric_of(m),
                                     cf=stem in in_sets or os.path.isdir(os.path.join(self.root, entry, CF_DIR, stem))))
            svg = entry + '.svg'
            deleted = os.path.join(self.root, entry, DELETED, 'preview')
            designs.append(dict(name=entry, variants=variants,
                                svg=svg if os.path.exists(os.path.join(self.root, svg)) else None,
                                deleted=len(os.listdir(deleted)) if os.path.isdir(deleted) else 0))
        return dict(root=self.root, designs=designs, styles=STYLE_NAMES, can_undo=bool(self.undo), id=self.id, max_trims=MAX_TRIMS, limits=good_limits('4x4'),
                    cf=cf_choices())

    def files_of(self, d, tag):
        """every file of the variant: <format folder>/<tag>.<ext>, also in ready/<format folder>
        and review/<format folder> (a batch with the quality check, cross_batch.py --sale)"""
        out = []
        for sub in os.listdir(d):
            p = os.path.join(d, sub)
            if sub in (DELETED, CF_DIR) or not os.path.isdir(p):
                continue
            if sub in QC_PLACES:
                for fmt in os.listdir(p):
                    q = os.path.join(p, fmt)
                    if os.path.isdir(q):
                        out += [(os.path.join(sub, fmt), f) for f in os.listdir(q) if os.path.splitext(f)[0] == tag]
                continue
            for f in os.listdir(p):
                if os.path.splitext(f)[0] == tag:
                    out.append((sub, f))
        return out

    def delete(self, design, tag):
        with self.lock:
            d = self.design_dir(design)
            tag = self.check_tag(tag)
            moves = []
            for sub, f in self.files_of(d, tag):
                dst_dir = os.path.join(d, DELETED, sub)
                os.makedirs(dst_dir, exist_ok=True)
                src, dst = os.path.join(d, sub, f), os.path.join(dst_dir, f)
                if os.path.exists(dst):
                    os.remove(dst)
                shutil.move(src, dst)
                moves.append((src, dst))
            if not moves:
                raise ValueError('nothing to delete')
            self.undo.append((design, moves))
            return len(moves)

    def undo_last(self):
        with self.lock:
            if not self.undo:
                raise ValueError('nothing to undo')
            design, moves = self.undo.pop()
            for src, dst in moves:
                if os.path.exists(dst):
                    shutil.move(dst, src)
            return design, os.path.splitext(os.path.basename(moves[0][0]))[0]

    def stats(self, design):
        """{variant: what its PES holds} for the cards: colours, colour changes, trims, stitches, size"""
        d = self.design_dir(design)
        prev = os.path.join(d, 'preview')
        out = {}
        for f in os.listdir(prev):
            tag, ext = os.path.splitext(f)
            if ext.lower() != '.png':
                continue
            pes = next((os.path.join(d, sub, g) for sub, g in self.files_of(d, tag) if g.lower().endswith('.pes')), None)
            if pes:
                st = pes_stats(pes)
                if st:
                    m = TAG_RE.match(tag)
                    st = dict(st, why=verdict(st, m.group('hoop') if m else '4x4'))
                    st['good'] = not st['why']
                out[tag] = st
        return out

    # ------------------------------------------------------------------ Creative Fabrica
    def variant_info(self, design, tag):
        """what the batch made the variant from: svg, style, colours, shades, threads"""
        d = self.design_dir(design)
        tag = self.check_tag(tag)
        m = TAG_RE.match(tag)
        if not m or m.group('name') != design:
            raise ValueError('this variant was not made by a batch file: its style is not in its name')
        svg = os.path.join(self.root, design + '.svg')
        if not os.path.exists(svg):
            raise ValueError(f'{design}.svg is not in {self.root}: it is needed to convert the drawing again')
        pes = next((os.path.join(d, sub, f) for sub, f in self.files_of(d, tag) if f.lower().endswith('.pes')), None)
        return dict(svg=svg, style=m.group('style'), colors=int(m.group('colors')) if m.group('colors') else None,
                    shades={'blend': 'blend', 'nearest': 'merge'}.get(m.group('shades') or '', None),
                    hoop=m.group('hoop'), fabric=fabric_of(m) or 'light', threads=thread_brand(pes),
                    out=os.path.join(d, CF_DIR, tag))

    def cf_defaults(self, design, tag):
        v = self.variant_info(design, tag)
        old = None
        if os.path.isdir(v['out']):
            old = sorted(os.listdir(v['out']))
        return dict(threads=v['threads'], fabric=v['fabric'], out=v['out'], existing=old)

    def open_folder(self, path):
        """show a folder of this root in Explorer / Finder"""
        path = os.path.abspath(path)
        if os.path.commonpath([path, self.root]) != self.root or not os.path.isdir(path):
            raise ValueError('not a folder of the results')
        if os.name == 'nt':
            os.startfile(path)
        else:
            subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', path])


_STATS = {}                     # (path, mtime, size) -> pes_stats


def fabric_of(m):
    """fabric of a batch variant from its name (cross_batch.py --fabric): '' light, 'dark', or '#rrggbb'"""
    f = (m.group('fabric') or '') if m else ''
    return '#' + f[3:] if f.startswith('fab') else f


def pes_stats(path):
    """what one PES file holds: thread colours (different threads), colour blocks, trims (as qc.py
    counts them: cuts inside a colour, not the cut at a colour change or the end), jumps left uncut,
    stitches, size in mm. None when the file cannot be read"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime, st.st_size)
    if key in _STATS:
        return _STATS[key]
    try:
        import pyembroidery as pe
        pat = pe.read(path)
        changes = stitches = jumps = travels = 0
        cut = True                      # the thread is cut (start, colour change or trim)
        in_jump = started = False
        for _, _, c in pat.stitches:
            cmd = c & pe.COMMAND_MASK
            if cmd == pe.COLOR_CHANGE:
                changes += 1
                cut = True
            elif cmd == pe.TRIM:
                cut = True
            elif cmd == pe.END:
                break
            elif cmd == pe.JUMP:
                if started and not in_jump:
                    travels += 1        # a move without stitching (a jump), cut or not
                    if not cut:
                        jumps += 1      # thread left lying across: to cut by hand
                in_jump = True
            elif cmd == pe.STITCH:
                stitches += 1
                started, in_jump, cut = True, False, False
        x0, y0, x1, y1 = pat.bounds()
        threads = [t.hex_color() for t in pat.threadlist][:changes + 1]
        sys.path.insert(0, ROOT)
        import qc
        q = qc.measure(pat)
        res = dict(colors=len(set(threads)) or 1, blocks=changes + 1, trims=q['trims'], jumps=travels, loose_jumps=jumps,
                   stitches=stitches, min_stitch=q['min_stitch'], short=q['short'],
                   w_mm=round((x1 - x0) / 10, 1), h_mm=round((y1 - y0) / 10, 1))
    except Exception:
        res = None
    _STATS[key] = res
    return res


def good_limits(hoop):
    """what a likely-good file keeps: qc.py's sale limits with at most MAX_TRIMS trims; the stitch
    limit (13000 for a 4x4 hoop) grows with the hoop's area"""
    sys.path.insert(0, ROOT)
    import qc
    lim = dict(qc.LIMITS, trims=MAX_TRIMS)
    try:
        w, h = (float(x) for x in hoop.split('x'))
        if max(w, h) > 20:             # a sewing field in mm (150x200), not a hoop in inches
            w, h = w / 25.4, h / 25.4
        lim['stitches'] = int(round(lim['stitches'] * max(1.0, w * h / 16.0), -2))
    except (ValueError, AttributeError):
        pass
    return lim


def verdict(st, hoop):
    """[why the file is not likely good], empty = likely good (lit green)"""
    lim = good_limits(hoop)
    why = []
    if st['trims'] > lim['trims']:
        why.append(f"{st['trims']} trims (most {lim['trims']})")
    if st['loose_jumps']:
        why.append(f"{st['loose_jumps']} jumps without a trim")
    if st['blocks'] > lim['colors']:
        why.append(f"{st['blocks']} colour blocks (most {lim['colors']})")
    if st['stitches'] > lim['stitches']:
        why.append(f"{st['stitches']:,} stitches (most {lim['stitches']:,})")
    if st['short'] and st['min_stitch'] < lim['min_stitch'] - 1e-6:
        why.append(f"{st['short']} stitches shorter than {lim['min_stitch']:g} mm")
    return why


def packed_tags(cf_dir):
    """variants that are in a Creative Fabrica pack of several variants (its pack.json)"""
    out = set()
    if os.path.isdir(cf_dir):
        for sub in os.listdir(cf_dir):
            try:
                with open(os.path.join(cf_dir, sub, PACK_JSON), encoding='utf-8') as f:
                    out.update(json.load(f).get('variants') or [])
            except (OSError, ValueError):
                pass
    return out


def thread_brand(pes):
    """the --threads brand the batch wrote into a PES (its thread list); Madeira Polyneon when none
    (a pack for sale names real threads)"""
    if not pes:
        return 'madeira-polyneon'
    try:
        import pyembroidery as pe
        sys.path.insert(0, ROOT)
        import threads
        for th in pe.read(pes).threadlist:
            for key, (_, brand, chart) in threads.BRANDS.items():
                if th.brand == brand and th.chart == chart:
                    return key
        return 'madeira-polyneon'
    except Exception:
        return 'madeira-polyneon'


def cf_choices():
    """hoops, formats and thread brands the page offers for a Creative Fabrica pack"""
    try:
        sys.path.insert(0, ROOT)
        import cfpack
        import pesio
        import threads
        return dict(hoops=CF_HOOPS, default_hoops=CF_DEFAULT_HOOPS, formats=list(pesio.FORMATS),
                    default_formats=list(cfpack.DEFAULT_FORMATS), threads=list(threads.BRANDS), fabrics=FABRICS)
    except Exception as e:          # an svg2pes too old for packs
        return dict(error=f'Creative Fabrica packs need cfpack.py ({e})')


class CFJobs:
    """Creative Fabrica packs being made, each in its own python process (make_cf_pack below);
    CF_PARALLEL at a time, the others wait their turn"""
    def __init__(self, store, parallel=None):
        self.store = store
        self.jobs = {}
        self.lock = threading.Lock()
        self.turn = threading.Semaphore(parallel or CF_PARALLEL)

    def start(self, body):
        design = body.get('design', '')
        tags = body.get('tags') or []
        tag = body.get('tag', '') or (tags[0] if tags else '')
        v = self.store.variant_info(design, tag)
        hoops = [h for h in body.get('hoops') or [] if re.fullmatch(r'\d+(?:\.\d+)?x\d+(?:\.\d+)?', str(h))]
        formats = [f for f in body.get('formats') or [] if re.fullmatch(r'[a-z0-9]+', str(f))]
        if not hoops or not formats:
            raise ValueError('Choose at least one hoop size and one file format')
        threads_ = body.get('threads') or v['threads']
        fabric = body.get('fabric') or v['fabric']
        look = body.get('look') or 'preview'
        if look not in ('preview', 'realistic'):
            raise ValueError('bad picture look')
        if fabric not in FABRICS and not re.fullmatch(r'#[0-9a-f]{6}', fabric):
            raise ValueError('bad fabric')
        spec = dict(svg=v['svg'], style=v['style'], colors=v['colors'], shades=v['shades'], threads=threads_,
                    fabric=fabric, look=look, hoops=hoops, formats=formats, out=v['out'],
                    name=str(body.get('name') or '').strip() or None,
                    title=str(body.get('title') or '').strip() or None)
        if tags:                        # one pack holding several variants
            variants = []
            for t in tags:
                vi = self.store.variant_info(design, t)
                key = t[len(design) + 1:] if t.startswith(design + '_') else t
                key = re.sub(r'_\d+x\d+$', '', key)
                if any(x['key'] == key for x in variants):
                    continue            # differs only by hoop: the pack makes every hoop anyway
                label = STYLE_NAMES.get(vi['style'], vi['style']) + (f", {vi['colors']} colours" if vi['colors'] else '') \
                    + (f", {vi['shades']}" if vi['shades'] else '')
                variants.append(dict(tag=t, key=key, label=label, style=vi['style'], colors=vi['colors'],
                                     shades=vi['shades'], threads=threads_ if body.get('threads') else vi['threads']))
            folder = re.sub(r'[^\w.-]+', '_', spec['name'] or design + '_set').strip('_') or 'set'
            spec.update(variants=variants, tags=list(tags), out=os.path.join(os.path.dirname(v['out']), folder))
            v = dict(v, out=spec['out'])
        with self.lock:
            for j in self.jobs.values():
                if j['out'] == v['out'] and j['state'] in ('working', 'waiting'):
                    raise ValueError('this pack is being made already')
            jid = secrets.token_hex(6)
            job = dict(id=jid, design=design, tag=tag, out=v['out'], state='waiting', line='waiting its turn', files=[], error='')
            self.jobs[jid] = job
        threading.Thread(target=self._run, args=(job, spec), daemon=True).start()
        return jid

    def _run(self, job, spec):
        with self.turn:
            job['state'], job['line'] = 'working', 'starting'
            self._make(job, spec)

    def _make(self, job, spec):
        try:
            p = subprocess.Popen([sys.executable, os.path.abspath(__file__), '--make-cf-pack', json.dumps(spec)],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                                 errors='replace', cwd=ROOT)
            last = ''
            for line in p.stdout:
                line = line.strip()
                if line.startswith('CF-DONE '):
                    job['files'] = json.loads(line[8:])
                elif line:
                    last = line
                    if line.startswith('Creative Fabrica pack:'):
                        job['line'] = line.split(':', 1)[1].strip()
            p.wait()
            if p.returncode == 0 and job['files']:
                job['state'] = 'done'
            else:
                job['state'], job['error'] = 'failed', last or 'failed'
        except Exception as e:
            job['state'], job['error'] = 'failed', str(e)

    def status(self, jid):
        job = self.jobs.get(jid)
        if not job:
            raise ValueError('no such job')
        return job


def variant_options(spec):
    """converter options of a batch variant: its style, colours, lost colours, thread brand, fabric"""
    sys.path.insert(0, ROOT)
    import svg2pes
    argv = [spec['svg'], '--style', spec['style'], '--fabric', spec['fabric'], '--threads', spec['threads']]
    if spec.get('colors'):
        argv += ['--colors', str(spec['colors'])]
        if spec.get('shades') and spec['style'] not in ('sketch', 'sketch-tatami', 'sketch-crosshatch', 'cross-sale',
                                                        'cross-sale-outline', 'cross-sale-half'):
            argv += ['--shades', spec['shades']]
    args = svg2pes.parse_args(argv)
    return {k: getattr(args, k) for k in svg2pes.default_options()}


def make_cf_set(spec):
    """(child process) one pack holding several variants (cfpack.build_set), into spec['out']"""
    import cfpack
    import presets
    import svg2pes
    variants = [dict(path=spec['svg'], options=variant_options(dict(spec, **v)), key=v['key'], label=v['label'],
                     style_name=next((s['name'] for s in presets.STYLES if s['id'] == v['style']), None))
                for v in spec['variants']]
    res = cfpack.build_set(variants, hoops=spec['hoops'], formats=spec['formats'], name=spec.get('name'),
                           title=spec.get('title'), convert=svg2pes.convert, look=spec.get('look') or 'preview',
                           progress=lambda what, i, n: print(f'Creative Fabrica pack: {what} ({i + 1}/{n + 1})', flush=True))
    os.makedirs(spec['out'], exist_ok=True)
    files = {res['name'] + '.zip': res['zip'], res['name'] + '_listing.txt': res['listing'].encode('utf-8')}
    for fname, data in files.items():
        with open(os.path.join(spec['out'], fname), 'wb') as f:
            f.write(data)
    with open(os.path.join(spec['out'], PACK_JSON), 'w', encoding='utf-8') as f:
        json.dump(dict(variants=spec.get('tags') or [v['tag'] for v in spec['variants']], hoops=spec['hoops'], formats=spec['formats'],
                       contents=res['variants']), f, indent=1)
    print('CF-DONE ' + json.dumps(list(files) + [PACK_JSON]), flush=True)


def make_cf_pack(spec):
    """(child process) build one Creative Fabrica pack with cfpack.build and write its files into spec['out']"""
    sys.path.insert(0, ROOT)
    if spec.get('variants'):
        return make_cf_set(spec)
    import cfpack
    import presets
    import svg2pes
    options = variant_options(spec)
    style_name = next((s['name'] for s in presets.STYLES if s['id'] == spec['style']), None)
    kw = {}
    if 'look' in cfpack.build.__code__.co_varnames:     # pictures like the previews here (cfpack look=)
        kw['look'] = spec.get('look') or 'preview'
    res = cfpack.build(spec['svg'], options, hoops=spec['hoops'], formats=spec['formats'], name=spec.get('name'),
                       title=spec.get('title'), style_name=style_name, convert=svg2pes.convert,
                       progress=lambda what, i, n: print(f'Creative Fabrica pack: {what} ({i + 1}/{n + 1})', flush=True),
                       **kw)
    # cfpack.build gives the separate upload files (files) or, in older versions, one ZIP (zip)
    files = res.get('files') or {res['name'] + '.zip': res['zip']}
    os.makedirs(spec['out'], exist_ok=True)         # a pack made again overwrites its files
    for fname, data in files.items():
        with open(os.path.join(spec['out'], fname), 'wb') as f:
            f.write(data)
    print('CF-DONE ' + json.dumps(list(files)), flush=True)


PAGE = r'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>svg2pes results</title>
<style>
:root { --bg:#f6f4f1; --card:#fff; --ink:#2b2824; --mute:#7a736b; --line:#e3ded7; --acc:#b0413e; }
* { box-sizing:border-box; }
body { margin:0; font:14px/1.4 system-ui, "Segoe UI", sans-serif; background:var(--bg); color:var(--ink); display:flex; height:100vh; }
#side { width:260px; flex:none; border-right:1px solid var(--line); overflow:auto; background:#fbfaf8; }
#side h1 { font-size:15px; margin:14px 14px 4px; }
#side .root { color:var(--mute); font-size:12px; margin:0 14px 10px; word-break:break-all; }
#side input { margin:0 14px 8px; width:calc(100% - 28px); padding:6px 8px; border:1px solid var(--line); border-radius:6px; }
.d { padding:7px 14px; cursor:pointer; display:flex; justify-content:space-between; gap:8px; border-left:3px solid transparent; }
.d:hover { background:#f0ece6; }
.d.on { background:#ece6dd; border-left-color:var(--acc); font-weight:600; }
.d span { color:var(--mute); font-weight:400; font-size:12px; flex:none; }
.d .nm { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#main { flex:1; overflow:auto; padding:0 18px 40px; }
#bar { position:sticky; top:0; background:var(--bg); padding:12px 0 10px; z-index:2; border-bottom:1px solid var(--line); margin-bottom:14px; }
#bar h2 { margin:0 0 8px; font-size:17px; display:flex; align-items:center; gap:12px; }
#bar h2 img { height:44px; background:#fff; border:1px solid var(--line); border-radius:4px; }
.row { display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; margin-top:4px; }
.grp { display:flex; gap:4px; align-items:center; flex-wrap:wrap; }
.grp b { font-weight:600; color:var(--mute); font-size:12px; margin-right:2px; }
.chip { border:1px solid var(--line); background:#fff; border-radius:14px; padding:3px 10px; cursor:pointer; font-size:12.5px; user-select:none; }
.chip.on { background:var(--ink); color:#fff; border-color:var(--ink); }
button { font:inherit; border:1px solid var(--line); background:#fff; border-radius:6px; padding:5px 10px; cursor:pointer; }
button:disabled { opacity:.45; cursor:default; }
#grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(var(--w, 240px), 1fr)); gap:14px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px; overflow:hidden; position:relative; }
.card img { width:100%; aspect-ratio:1; object-fit:contain; display:block; background:#fff; cursor:zoom-in; }
.card .lab { padding:6px 9px; font-size:12.5px; display:flex; justify-content:space-between; gap:6px; border-top:1px solid var(--line); }
.card .lab span { color:var(--mute); }
.card .lab label { display:flex; gap:6px; align-items:center; cursor:pointer; min-width:0; }
.card .lab input { margin:0; width:15px; height:15px; accent-color:#3d6b4f; flex:none; }
.card.sel { border-color:#3d6b4f; box-shadow:0 0 0 2px #3d6b4f; }
.card .info { padding:0 9px 7px; font-size:12px; color:var(--ink); display:flex; flex-wrap:wrap; gap:2px 10px; min-height:18px; }
.card .info span { white-space:nowrap; }
.card .info .bad { color:var(--acc); font-weight:700; }
.card .info .m { color:var(--mute); }
.card .info b { font-size:13px; }
.card.good { border-color:#4f9a62; box-shadow:0 0 0 2px #4f9a62; background:#f1f8f2; }
.card.good .lab { background:#e3f1e6; }
.card .why { padding:0 9px 7px; font-size:11.5px; color:#a0621a; }
.card .ok { padding:0 9px 7px; font-size:11.5px; color:#2f7a45; font-weight:700; }
.card.sel.good { box-shadow:0 0 0 2px #4f9a62, 0 0 0 5px #3d6b4f; }
#cfd .mode { background:#f3f7f4; border:1px solid #cfe0d4; border-radius:8px; padding:8px 10px; }
#selbar { display:flex; gap:6px; align-items:center; }
#selbar .go { background:#3d6b4f; color:#fff; border-color:#3d6b4f; }
#cfmsg table { border-collapse:collapse; width:100%; font-size:12.5px; margin-top:6px; }
#cfmsg td { padding:3px 6px; border-top:1px solid var(--line); vertical-align:top; word-break:break-all; }
#cfmsg td.ok { color:#3d6b4f; font-weight:600; white-space:nowrap; }
#cfmsg td.st { color:var(--mute); white-space:nowrap; }
.card .del { position:absolute; top:6px; right:6px; background:rgba(255,255,255,.92); color:var(--acc); border-color:#e6c9c8; font-weight:700; padding:2px 9px; }
.card .del:hover { background:var(--acc); color:#fff; }
.card .cf { position:absolute; top:6px; left:6px; background:rgba(255,255,255,.92); color:#3d6b4f; border-color:#cfe0d4; font-weight:700; font-size:12px; padding:2px 7px; }
.card .cf:hover { background:#3d6b4f; color:#fff; }
.card .cf.made { background:#3d6b4f; color:#fff; }
.empty { color:var(--mute); padding:40px 0; }
#cfd { position:fixed; inset:0; background:rgba(20,18,16,.55); display:none; align-items:center; justify-content:center; z-index:11; }
#cfd.on { display:flex; }
#cfd .box { background:#fff; border-radius:10px; padding:18px 20px; width:min(560px, 94vw); max-height:92vh; overflow:auto; box-shadow:0 10px 40px rgba(0,0,0,.25); }
#cfd h3 { margin:0 0 4px; font-size:16px; }
#cfd .sub { color:var(--mute); font-size:12.5px; margin-bottom:12px; word-break:break-all; }
#cfd .f { margin:10px 0; }
#cfd .f b { display:block; font-size:12px; color:var(--mute); margin-bottom:4px; font-weight:600; }
#cfd label { margin-right:12px; white-space:nowrap; }
#cfd input[type=text], #cfd select { width:100%; padding:6px 8px; border:1px solid var(--line); border-radius:6px; font:inherit; }
#cfd .two { display:flex; gap:12px; } #cfd .two > div { flex:1; }
#cfd .acts { display:flex; gap:8px; justify-content:flex-end; margin-top:14px; }
#cfd .go { background:#3d6b4f; color:#fff; border-color:#3d6b4f; }
#cfmsg { margin-top:12px; font-size:13px; }
#cfmsg .path { font-family:ui-monospace, Consolas, monospace; background:#f3f1ee; padding:6px 8px; border-radius:6px; word-break:break-all; margin:6px 0; }
#cfmsg ul { margin:4px 0 0 18px; padding:0; }
#cfmsg .err { color:var(--acc); }
#lb { position:fixed; inset:0; background:rgba(20,18,16,.88); display:none; align-items:center; justify-content:center; z-index:9; flex-direction:column; gap:10px; }
#lb.on { display:flex; }
#lb img { max-width:92vw; max-height:82vh; background:#fff; border-radius:6px; }
#lb .cap { color:#fff; font-size:14px; }
#lb .btns { display:flex; gap:8px; }
#lb .btns button.d2 { color:#fff; background:var(--acc); border-color:var(--acc); }
#toast { position:fixed; bottom:18px; left:50%; transform:translateX(-50%); background:var(--ink); color:#fff; padding:8px 14px; border-radius:8px; display:none; z-index:10; }
</style></head><body>
<div id="side"><h1>Results</h1><div class="root" id="root"></div>
<input id="q" placeholder="Find a drawing"><div id="list"></div></div>
<div id="main"><div id="bar"></div><div id="grid"></div></div>
<div id="lb"><img id="lbimg" alt=""><div class="cap" id="lbcap"></div>
<div class="btns"><button id="lbprev">&larr; Previous</button><button class="d2" id="lbdel">Delete (Del)</button>
<button id="lbnext">Next &rarr;</button><button id="lbcf">Creative Fabrica pack</button><button id="lbclose">Close (Esc)</button></div></div>
<div id="cfd"><div class="box">
<h3 id="cfh">Export for Creative Fabrica</h3><div class="sub" id="cfsub"></div>
<div class="f mode" id="cfmode"><b>Several variants</b><label><input type="radio" name="cfset" value="one" checked> One pack with all of them</label>
<label><input type="radio" name="cfset" value="each"> A separate pack for each</label></div>
<div class="f"><b>Hoop sizes (the design is made again to fill each hoop)</b><div id="cfhoops"></div></div>
<div class="f"><b>File formats</b><div id="cfformats"></div></div>
<div class="f two"><div><b>Thread brand</b><select id="cfthreads"></select></div>
<div><b>Fabric</b><select id="cffabric"><option value="light">Light (white areas left bare)</option><option value="dark">Dark (white areas sewn)</option></select></div></div>
<div class="f"><b>Pictures</b><label><input type="radio" name="cflook" value="preview" checked> Like the previews here</label>
<label><input type="radio" name="cflook" value="realistic"> Realistic (thread on woven fabric)</label></div>
<div class="f"><b>Product title (empty: made from the file name)</b><input type="text" id="cftitle"></div>
<div class="f"><b id="cfnamelab">File name (empty: made from the drawing's file name)</b><input type="text" id="cfname"></div>
<div id="cfmsg"></div>
<div class="acts"><button id="cfopen" style="display:none">Open folder</button><button id="cfclose">Close</button><button class="go" id="cfgo">Make pack</button></div>
</div></div>
<div id="toast"></div>
<script>
let data = null, cur = null, shown = [], lbi = -1, stats = {}, statsFor = null;
const sel = new Set();                   // variants ticked for "Make CF packs"
const F = { style: new Set(), colors: new Set(), shades: new Set(), fabric: new Set(), hoop: new Set() };
let goodOnly = false;
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const img = (d, t) => '/img/' + encodeURIComponent(d) + '/' + encodeURIComponent(t) + '.png';

async function load(keep) {
  data = await (await fetch('/api/list')).json();
  $('root').textContent = data.root;
  if (!keep || !data.designs.find(d => d.name === cur)) cur = data.designs.length ? data.designs[0].name : null;
  side(); show(); loadStats(keep);
}
async function loadStats(keep) {
  // what each variant's PES holds (colours, trims, ...): read after the cards are on screen
  const d = cur; if (!d) return;
  if (statsFor !== d || !keep) stats = {};
  statsFor = d;
  try { const j = await (await fetch('/api/stats?design=' + encodeURIComponent(d))).json(); if (cur === d && !j.error) { stats = j; fillStats(); } }
  catch (e) {}
}
const num = n => Number(n).toLocaleString('en-US');
function infoHtml(t) {
  const s = stats[t];
  if (!s) return statsFor === cur && Object.keys(stats).length ? '<span class="m">no PES file</span>' : '<span class="m">reading the PES…</span>';
  const many = s.trims > data.max_trims;
  return `<span title="Stitches"><b>${num(s.stitches)}</b> stitches</span>` +
    `<span title="Jumps: moves without stitching (trimmed or not)"><b>${s.jumps}</b> jump${s.jumps === 1 ? '' : 's'}</span>` +
    `<span class="${many ? 'bad' : ''}" title="Trims (cuts besides colour changes)${many ? ': more than ' + data.max_trims : ''}"><b>${s.trims}</b> trim${s.trims === 1 ? '' : 's'}</span>` +
    `<span title="Different thread colours${s.blocks !== s.colors ? ' (' + s.blocks + ' colour blocks: some colours are sewn twice)' : ''}"><b>${s.colors}</b> colour${s.colors === 1 ? '' : 's'}${s.blocks !== s.colors ? ' <span class="m">(' + s.blocks + ' blocks)</span>' : ''}</span>` +
    (s.loose_jumps ? `<span class="bad" title="Jumps without a trim: threads to cut by hand">${s.loose_jumps} uncut jump${s.loose_jumps === 1 ? '' : 's'}</span>` : '') +
    `<span class="m">${s.w_mm} × ${s.h_mm} mm</span>`;
}
function verdictHtml(t) {
  const s = stats[t]; if (!s) return '';
  return s.good ? '<div class="ok">&check; Looks good</div>' : `<div class="why" title="${esc(s.why.join('; '))}">&#9888; ${esc(s.why.join(' · '))}</div>`;
}
function infoText(t) {
  const s = stats[t]; if (!s) return '';
  return `${num(s.stitches)} stitches · ${s.jumps} jumps · ${s.trims} trims · ${s.colors} colours${s.blocks !== s.colors ? ' (' + s.blocks + ' blocks)' : ''} · ${s.w_mm} × ${s.h_mm} mm · ${s.good ? 'looks good' : s.why.join(', ')}`;
}
function fillStats() {
  if (goodOnly) return show();
  document.querySelectorAll('#grid .info').forEach(e => {
    e.innerHTML = infoHtml(e.dataset.t);
    e.nextElementSibling.outerHTML = `<div class="vd">${verdictHtml(e.dataset.t)}</div>`;
    e.closest('.card').classList.toggle('good', !!(stats[e.dataset.t] || {}).good);
  });
  goodCount();
  if (lbi >= 0) lbShow(lbi);
}
function goodCount() {
  const d = design(), e = $('goodn'); if (!d || !e) return;
  const n = d.variants.filter(v => (stats[v.tag] || {}).good).length;
  e.textContent = Object.keys(stats).length ? `${n} look${n === 1 ? 's' : ''} good` : 'checking…';
}
function side() {
  const q = $('q').value.toLowerCase();
  $('list').innerHTML = data.designs.filter(d => d.name.toLowerCase().includes(q)).map(d =>
    `<div class="d${d.name === cur ? ' on' : ''}" data-n="${esc(d.name)}"><span class="nm" title="${esc(d.name)}">${esc(d.name)}</span><span>${d.variants.length}</span></div>`).join('')
    || '<div class="d">Nothing found</div>';
}
function design() { return data.designs.find(d => d.name === cur); }
function chips(key, values, label) {
  return `<div class="grp"><b>${label}</b>` + values.map(v =>
    `<span class="chip${F[key].has(String(v)) ? ' on' : ''}" data-k="${key}" data-v="${esc(v)}">${esc(label === 'Style' ? (data.styles[v] || v) : v)}</span>`).join('') + '</div>';
}
function show() {
  const d = design();
  if (!d) { $('bar').innerHTML = '<h2>No results here</h2>'; $('grid').innerHTML =
    '<div class="empty">Run view_results.bat in the folder where you ran cross_folder.bat or sketch_folder.bat.</div>'; return; }
  const uniq = k => [...new Set(d.variants.map(v => v[k]).filter(v => v !== null && v !== ''))].sort((a, b) => a > b ? 1 : -1);
  const fabrics = [...new Set(d.variants.map(v => v.fabric || 'light'))].sort();
  shown = d.variants.filter(v => (!F.style.size || F.style.has(v.style)) &&
    (!F.colors.size || F.colors.has(String(v.colors)) || v.colors === null) &&
    (!F.shades.size || F.shades.has(v.shades) || !v.shades) && (!F.hoop.size || F.hoop.has(v.hoop)) &&
    (!F.fabric.size || F.fabric.has(v.fabric || 'light')) &&
    (!goodOnly || (stats[v.tag] || {}).good));
  $('bar').innerHTML = `<h2>${d.svg ? `<img src="/svg/${encodeURIComponent(d.svg)}" alt="">` : ''}${esc(d.name)}
    <span style="font-weight:400;color:var(--mute);font-size:13px">${shown.length} of ${d.variants.length} shown${d.deleted ? ', ' + d.deleted + ' deleted' : ''}</span></h2>
    <div class="row">${chips('style', uniq('style'), 'Style')}${chips('colors', uniq('colors'), 'Colours')}${chips('shades', uniq('shades'), 'Lost colours')}${fabrics.length > 1 ? chips('fabric', fabrics, 'Fabric') : ''}${chips('hoop', uniq('hoop'), 'Hoop')}
    <div class="grp"><b>Size</b><input type="range" id="sz" min="140" max="520" value="${parseInt(getComputedStyle($('grid')).getPropertyValue('--w')) || 240}"></div>
    <button id="undo"${data.can_undo ? '' : ' disabled'}>Undo delete</button>
    <div class="grp"><b>Check</b><span class="chip${goodOnly ? ' on' : ''}" id="goodonly" title="Likely good: at most ${data.max_trims} trims, no uncut jumps, at most ${data.limits.colors} colour blocks, at most ${num(data.limits.stitches)} stitches in a 4x4 hoop (more in bigger hoops), no stitches under ${data.limits.min_stitch} mm">Only good ones</span><span id="goodn" style="color:#2f7a45;font-size:12.5px;font-weight:600"></span></div>
    <div class="grp" id="selbar"><b>Creative Fabrica</b><button id="selall">Tick all shown</button><button id="selnone"${sel.size ? '' : ' disabled'}>Untick</button>
    <button class="go" id="selcf"${sel.size ? '' : ' disabled'}>Make CF packs (${sel.size})</button></div></div>`;
  $('grid').innerHTML = shown.map((v, i) => `<div class="card${sel.has(v.tag) ? ' sel' : ''}${(stats[v.tag] || {}).good ? ' good' : ''}"><img loading="lazy" src="${img(d.name, v.tag)}" data-i="${i}" alt="">
    <button class="del" data-t="${esc(v.tag)}" title="Delete this variant in every format">&times;</button>
    <button class="cf${v.cf ? ' made' : ''}" data-t="${esc(v.tag)}" title="${v.cf ? 'Creative Fabrica pack made: open it or make it again' : 'Export for Creative Fabrica'}">CF${v.cf ? ' &check;' : ''}</button>
    <div class="lab"><label title="Tick to make Creative Fabrica packs of several variants at once"><input type="checkbox" class="pick" data-t="${esc(v.tag)}"${sel.has(v.tag) ? ' checked' : ''}>${esc(data.styles[v.style] || v.style || v.tag)}</label><span>${v.colors ? v.colors + ' col · ' : ''}${v.shades ? esc(v.shades) + ' · ' : ''}${v.fabric ? esc(v.fabric) + ' fabric · ' : ''}${esc(v.hoop)}</span></div>
    <div class="info" data-t="${esc(v.tag)}">${infoHtml(v.tag)}</div><div class="vd">${verdictHtml(v.tag)}</div></div>`).join('')
    || '<div class="empty">No variants match the filters.</div>';
  goodCount();
}
function toast(t) { const e = $('toast'); e.textContent = t; e.style.display = 'block'; clearTimeout(e._t); e._t = setTimeout(() => e.style.display = 'none', 2500); }
async function post(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  const j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j;
}
async function del(tag) {
  try { const j = await post('/api/delete', { design: cur, tag }); sel.delete(tag); toast(`Deleted ${tag} (${j.files} files moved to _deleted)`); }
  catch (e) { toast('Error: ' + e.message); }
  await load(true);
}
function lbShow(i) {
  if (!shown.length) { lbClose(); return; }
  lbi = Math.max(0, Math.min(i, shown.length - 1)); const v = shown[lbi];
  $('lbimg').src = img(cur, v.tag); $('lbcap').textContent = `${lbi + 1} / ${shown.length}   ${v.tag}   ${infoText(v.tag)}`; $('lb').classList.add('on');
}
function lbClose() { $('lb').classList.remove('on'); lbi = -1; }

$('list').onclick = e => { const n = e.target.closest('.d'); if (n && n.dataset.n && n.dataset.n !== cur) { cur = n.dataset.n; sel.clear(); side(); show(); loadStats(); $('main').scrollTop = 0; } };
$('q').oninput = side;
$('bar').onclick = async e => {
  const c = e.target.closest('.chip');
  if (c && c.dataset.k) { const s = F[c.dataset.k]; s.has(c.dataset.v) ? s.delete(c.dataset.v) : s.add(c.dataset.v); show(); }
  if (e.target.id === 'goodonly') { goodOnly = !goodOnly; show(); }
  if (e.target.id === 'selall') { shown.forEach(v => sel.add(v.tag)); show(); }
  if (e.target.id === 'selnone') { sel.clear(); show(); }
  if (e.target.id === 'selcf') cfOpen([...sel]);
  if (e.target.id === 'undo') { try { const j = await post('/api/undo'); toast('Restored ' + j.tag); cur = j.design; } catch (er) { toast('Error: ' + er.message); } load(true); }
};
$('bar').oninput = e => { if (e.target.id === 'sz') $('grid').style.setProperty('--w', e.target.value + 'px'); };
$('grid').onchange = e => {
  const p = e.target.closest('.pick'); if (!p) return;
  p.checked ? sel.add(p.dataset.t) : sel.delete(p.dataset.t);
  p.closest('.card').classList.toggle('sel', p.checked);
  $('selnone').disabled = $('selcf').disabled = !sel.size; $('selcf').textContent = `Make CF packs (${sel.size})`;
};
$('grid').onclick = e => {
  const b = e.target.closest('.del'); if (b) return del(b.dataset.t);
  const c = e.target.closest('.cf'); if (c) return cfOpen([c.dataset.t]);
  const i = e.target.closest('img'); if (i) lbShow(+i.dataset.i);
};
$('lbprev').onclick = () => lbShow(lbi - 1); $('lbnext').onclick = () => lbShow(lbi + 1); $('lbclose').onclick = lbClose;
$('lbdel').onclick = async () => { const i = lbi; await del(shown[i].tag); lbShow(i); };
$('lb').onclick = e => { if (e.target.id === 'lb') lbClose(); };
$('lbcf').onclick = () => cfOpen([shown[lbi].tag]);

let cfTags = [], cfOut = null, cfTimer = null;
const boxes = (id, all, on) => $(id).innerHTML = all.map(v =>
  `<label><input type="checkbox" value="${esc(v)}"${on.includes(v) ? ' checked' : ''}> ${esc(id === 'cfformats' ? v.toUpperCase() : v)}</label>`).join('');
const checked = id => [...$(id).querySelectorAll('input:checked')].map(i => i.value);
function cfFiles(out, files) {
  return `Saved in:<div class="path">${esc(out)}</div><ul>${files.map(f => `<li>${esc(f)}</li>`).join('')}</ul>`;
}
// several packs of one drawing: each its own file names, <name>_<style>_<N>col (the hoop is left out:
// every pack is made again for each chosen hoop, so variants that differ only by hoop give one pack)
function packName(start, tag) {
  const rest = tag.startsWith(cur + '_') ? tag.slice(cur.length + 1) : tag;
  return (start || cur) + '_' + rest.replace(/_\d+x\d+$/, '');
}
async function cfOpen(tags) {
  const c = data.cf || {};
  if (c.error) return toast(c.error);
  if (!tags.length) return;
  cfTags = tags; clearInterval(cfTimer);
  const many = tags.length > 1;
  $('cfmode').style.display = many ? '' : 'none';
  cfTexts();
  $('cfmsg').innerHTML = ''; $('cfopen').style.display = 'none'; $('cfgo').disabled = false;
  boxes('cfhoops', c.hoops, c.default_hoops); boxes('cfformats', c.formats, c.default_formats);
  $('cfthreads').innerHTML = c.threads.map(t => `<option>${esc(t)}</option>`).join('');
  $('cfd').classList.add('on');
  try {
    const infos = await Promise.all(tags.map(async t =>
      [t, await (await fetch('/api/cfinfo?design=' + encodeURIComponent(cur) + '&tag=' + encodeURIComponent(t))).json()]));
    const bad = infos.filter(([, j]) => j.error);
    if (bad.length) { $('cfmsg').innerHTML = bad.map(([t, j]) => `<div class="err">${esc(many ? t + ': ' : '')}${esc(j.error)}</div>`).join(''); $('cfgo').disabled = true; return; }
    $('cfthreads').value = infos[0][1].threads;
    if (infos[0][1].fabric === 'light' || infos[0][1].fabric === 'dark') $('cffabric').value = infos[0][1].fabric;
    cfOut = many ? infos[0][1].out.replace(/[\\/][^\\/]*$/, '') : infos[0][1].out;
    const old = infos.filter(([, j]) => j.existing && j.existing.length);
    if (!many && old.length) { $('cfmsg').innerHTML = 'A pack was made before. ' + cfFiles(old[0][1].out, old[0][1].existing) + 'Make pack again to replace it.'; $('cfopen').style.display = ''; }
    else if (old.length) { $('cfmsg').innerHTML = `${old.length} of these already have a pack (${old.map(([t]) => esc(t)).join(', ')}): it will be replaced.`; $('cfopen').style.display = ''; }
  } catch (e) { $('cfmsg').innerHTML = `<span class="err">${esc(e.message)}</span>`; }
}
const cfSet = () => cfTags.length > 1 && document.querySelector('input[name=cfset]:checked').value === 'one';
function cfTexts() {
  const many = cfTags.length > 1, one = cfSet();
  const keys = [...new Set(cfTags.map(t => packName('', t).slice(cur.length + 1)))];
  $('cfh').textContent = many ? `Export ${cfTags.length} variants for Creative Fabrica` : 'Export for Creative Fabrica';
  $('cfsub').innerHTML = !many ? esc(cfTags[0]) : one
    ? `One pack with ${keys.length} variant${keys.length === 1 ? '' : 's'}, each in every hoop size and format below:<br>` + keys.map(esc).join('<br>')
      + (keys.length < cfTags.length ? '<br><i>Variants that differ only by hoop are in once: every hoop is made for each.</i>' : '')
    : 'One pack for each variant, saved in its own folder:<br>' + cfTags.map(esc).join('<br>');
  $('cfnamelab').textContent = !many ? "File name (empty: made from the drawing's file name)" : one
    ? `Pack and file names start with (empty: ${cur}); files are <name>_<style>_<colours>_<hoop>`
    : `File names start with (empty: ${cur}); the style and colours are added`;
  $('cfgo').textContent = !many ? 'Make pack' : one ? 'Make one pack' : `Make ${cfTags.length} packs`;
}
$('cfmode').onchange = cfTexts;
function cfClose() { $('cfd').classList.remove('on'); clearInterval(cfTimer); }
$('cfclose').onclick = cfClose;
$('cfd').onclick = e => { if (e.target.id === 'cfd') cfClose(); };
$('cfopen').onclick = () => post('/api/open', { path: cfOut }).catch(e => toast('Error: ' + e.message));
$('cfgo').onclick = async () => {
  const one = cfSet(), many = cfTags.length > 1 && !one, start = $('cfname').value.trim();
  const common = { design: cur, hoops: checked('cfhoops'), formats: checked('cfformats'), threads: $('cfthreads').value,
    look: document.querySelector('input[name=cflook]:checked').value, fabric: $('cffabric').value, title: $('cftitle').value };
  const jobs = [], skipped = [], names = new Set();
  if (one) {
    try { jobs.push({ tag: cfTags[0], name: start || cur, id: (await post('/api/cfpack', { ...common, tags: cfTags, name: start })).id, state: 'waiting', line: 'waiting its turn' }); }
    catch (e) { $('cfmsg').innerHTML = `<span class="err">${esc(e.message)}</span>`; return; }
  }
  for (const tag of one ? [] : cfTags) {
    const name = many ? packName(start, tag) : $('cfname').value;
    if (many && names.has(name)) { skipped.push(tag); continue; }
    names.add(name);
    try { jobs.push({ tag, name, id: (await post('/api/cfpack', { ...common, tag, name })).id, state: 'waiting', line: 'waiting its turn' }); }
    catch (e) { jobs.push({ tag, name, state: 'failed', error: e.message }); }
  }
  if (!many && jobs[0].state === 'failed') { $('cfmsg').innerHTML = `<span class="err">${esc(jobs[0].error)}</span>`; return; }
  $('cfgo').disabled = true; $('cfopen').style.display = 'none';
  const t0 = Date.now();
  const note = skipped.length ? `<div class="m" style="color:var(--mute)">Skipped (same pack as a variant that differs only by hoop): ${skipped.map(esc).join(', ')}</div>` : '';
  const draw = () => {
    const sec = Math.round((Date.now() - t0) / 1000);
    if (!many) {
      const j = jobs[0];
      if (j.state === 'done') $('cfmsg').innerHTML = cfFiles(j.out, j.files);
      else if (j.state === 'failed') $('cfmsg').innerHTML = `<span class="err">Failed: ${esc(j.error)}</span>`;
      else $('cfmsg').textContent = `Making the pack: ${j.line} (${sec} s)`;
      return;
    }
    const n = jobs.filter(j => j.state === 'done').length;
    $('cfmsg').innerHTML = `${n} of ${jobs.length} packs ready (${sec} s)` + note + '<table>' + jobs.map(j => `<tr><td>${esc(j.name)}</td>` +
      (j.state === 'done' ? `<td class="ok">&check; ${j.files.length} files</td>` : j.state === 'failed' ? `<td class="err">Failed: ${esc(j.error)}</td>` : `<td class="st">${esc(j.line)}</td>`) + '</tr>').join('') + '</table>' +
      (jobs.every(j => j.state === 'done' || j.state === 'failed') ? `Saved in:<div class="path">${esc(cfOut)}</div>` : '');
  };
  draw();
  clearInterval(cfTimer);
  cfTimer = setInterval(async () => {
    await Promise.all(jobs.filter(j => j.id && (j.state === 'working' || j.state === 'waiting')).map(async j => {
      try { Object.assign(j, await (await fetch('/api/cfstatus?id=' + j.id)).json()); } catch (e) {}
    }));
    draw();
    if (jobs.every(j => j.state === 'done' || j.state === 'failed')) {
      clearInterval(cfTimer); $('cfgo').disabled = false;
      if (!many) cfOut = jobs[0].out || cfOut;
      if (jobs.some(j => j.state === 'done')) { $('cfopen').style.display = ''; toast(many ? 'Creative Fabrica packs ready' : 'Creative Fabrica pack ready'); load(true); }
    }
  }, 1000);
};

document.onkeydown = async e => {
  if ($('cfd').classList.contains('on')) { if (e.key === 'Escape') cfClose(); return; }
  if (lbi < 0) return;
  if (e.key === 'Escape') lbClose();
  else if (e.key === 'ArrowRight') lbShow(lbi + 1);
  else if (e.key === 'ArrowLeft') lbShow(lbi - 1);
  else if (e.key === 'Delete') { const i = lbi; await del(shown[i].tag); lbShow(i); }
};
load();
</script></body></html>
'''


def make_handler(store, cfjobs=None):
    cfjobs = cfjobs or CFJobs(store)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def json(self, obj, code=200):
            self.send(code, json.dumps(obj).encode('utf-8'), 'application/json; charset=utf-8')

        def do_GET(self):
            path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
            try:
                if path == '/':
                    return self.send(200, PAGE.encode('utf-8'), 'text/html; charset=utf-8')
                if path == '/api/id':
                    return self.json({'id': store.id, 'root': store.root})
                if path == '/api/list':
                    return self.json(store.listing())
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
                if path == '/api/cfinfo':
                    try:
                        return self.json(store.cf_defaults(q.get('design', ''), q.get('tag', '')))
                    except ValueError as e:
                        return self.json({'error': str(e)})
                if path == '/api/stats':
                    return self.json(store.stats(q.get('design', '')))
                if path == '/api/cfstatus':
                    return self.json(cfjobs.status(q.get('id', '')))
                if path.startswith('/img/'):
                    design, _, tag = path[5:].partition('/')
                    f = os.path.join(store.design_dir(design), 'preview', store.check_tag(tag))
                    if not f.lower().endswith('.png'):
                        raise ValueError('not a preview')
                    with open(f, 'rb') as fh:
                        return self.send(200, fh.read(), 'image/png')
                if path.startswith('/svg/'):
                    name = path[5:]
                    if '/' in name or '\\' in name or not name.lower().endswith('.svg'):
                        raise ValueError('bad name')
                    with open(os.path.join(store.root, name), 'rb') as fh:
                        return self.send(200, fh.read(), 'image/svg+xml')
                self.json({'error': 'not found'}, 404)
            except (ValueError, OSError) as e:
                self.json({'error': str(e)}, 404)

        def do_POST(self):
            # the page is the only client: refuse requests sent from other sites
            origin = self.headers.get('Origin')
            if origin and urllib.parse.urlparse(origin).netloc != self.headers.get('Host'):
                return self.json({'error': 'forbidden'}, 403)
            n = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(n) or b'{}')
                if self.path == '/api/delete':
                    return self.json({'files': store.delete(body.get('design', ''), body.get('tag', ''))})
                if self.path == '/api/undo':
                    design, tag = store.undo_last()
                    return self.json({'design': design, 'tag': tag})
                if self.path == '/api/cfpack':
                    return self.json({'id': cfjobs.start(body)})
                if self.path == '/api/open':
                    store.open_folder(str(body.get('path', '')))
                    return self.json({'ok': True})
                self.json({'error': 'not found'}, 404)
            except (ValueError, OSError) as e:
                self.json({'error': str(e)}, 400)
    return H


class Server(ThreadingHTTPServer):
    # http.server turns SO_REUSEADDR on. On Windows that lets a second server bind a port an
    # older one still listens on, and the browser keeps talking to the old one (showing the
    # old folder). Ask for the port exclusively instead, so a busy port is skipped.
    allow_reuse_address = os.name != 'nt'

    def server_bind(self):
        if os.name == 'nt' and hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def answers_as(url, store):
    """True when the server at url is this one (not an older one sharing the port)"""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + 'api/id', timeout=3) as r:
            return json.loads(r.read()).get('id') == store.id
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', nargs='?', default='.', help='folder with the SVG files and their result folders')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--no-browser', action='store_true', help='do not open the browser')
    ap.add_argument('--make-cf-pack', metavar='JSON', help=argparse.SUPPRESS)   # the child process of "CF"
    a = ap.parse_args()
    if a.make_cf_pack:
        return make_cf_pack(json.loads(a.make_cf_pack))
    store = Store(a.folder)
    if not os.path.isdir(store.root):
        raise SystemExit(f'folder not found: {store.root}')
    srv = url = None
    for port in range(a.port, a.port + 20):
        try:
            s = Server(('127.0.0.1', port), make_handler(store))
        except OSError:
            continue
        threading.Thread(target=s.serve_forever, daemon=True).start()
        if answers_as(f'http://127.0.0.1:{port}/', store):
            srv, url = s, f'http://127.0.0.1:{port}/'
            break
        s.shutdown()
        s.server_close()
    if srv is None:
        raise SystemExit('no free port')
    if port != a.port:
        print(f'Port {a.port} is taken (an older view_results window may still be open), using {port}')
    n = len(store.listing()['designs'])
    print(f'{n} drawing(s) with results in {store.root}')
    print(f'Open {url}  (close this window to stop)')
    if not a.no_browser:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    srv.shutdown()


if __name__ == '__main__':
    sys.exit(main())
