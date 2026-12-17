"""
lettering.py - text written in a font, as an SVG drawing that svg2pes.py embroiders.

The letters become filled shapes, the same shape in two layers:
  fills    : the letters in the text colour (sewn by the colour styles: cross-stitch,
             hand fill, Jacobean...)
  outlines : the letters as ink (sewn by the line styles: running stitch round each letter,
             or a centre line through thin letters, or satin with --fill)
so every style of the converter can sew the text.

Fonts: the free (SIL Open Font License) fonts in fonts/ are listed in FONTS; any other
TrueType / OpenType font file (.ttf, .otf) can be given by its path. Variable fonts can be
made bolder or thinner (--text-weight). Kerning pairs of the font are used; letters the
font does not have are left out and named in the notes.

    python lettering.py "Happy birthday" out.svg --font great-vibes
    python lettering.py "Line one\\nLine two" out.svg --font C:/Windows/Fonts/arial.ttf
    python lettering.py --list                       the fonts that come with svg2pes
    python svg2pes.py --text "Anna" --font pacifico --style lines-filled
"""
import argparse
import io
import os
import sys
from xml.sax.saxutils import escape

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts')

# id: (file in fonts/, name, kind, note). kind groups them on the website.
FONTS = {
    'great-vibes': ('GreatVibes-Regular.ttf', 'Great Vibes', 'script', 'flowing wedding script'),
    'allura': ('Allura-Regular.ttf', 'Allura', 'script', 'light elegant script'),
    'dancing-script': ('DancingScript[wght].ttf', 'Dancing Script', 'script', 'lively script'),
    'pacifico': ('Pacifico-Regular.ttf', 'Pacifico', 'script', 'round bold script, good in satin'),
    'lobster': ('Lobster-Regular.ttf', 'Lobster', 'script', 'bold retro script'),
    'marck-script': ('MarckScript-Regular.ttf', 'Marck Script', 'script', 'handwritten script'),
    'sacramento': ('Sacramento-Regular.ttf', 'Sacramento', 'script', 'thin monoline script: one running line'),
    'montserrat': ('Montserrat[wght].ttf', 'Montserrat', 'sans', 'clean geometric letters'),
    'oswald': ('Oswald[wght].ttf', 'Oswald', 'sans', 'tall narrow letters'),
    'bebas-neue': ('BebasNeue-Regular.ttf', 'Bebas Neue', 'sans', 'tall capitals only'),
    'fredoka': ('Fredoka[wdth,wght].ttf', 'Fredoka', 'sans', 'soft rounded letters'),
    'comfortaa': ('Comfortaa[wght].ttf', 'Comfortaa', 'sans', 'rounded open letters'),
    'playfair-display': ('PlayfairDisplay[wght].ttf', 'Playfair Display', 'serif', 'classic high-contrast serif'),
    'abril-fatface': ('AbrilFatface-Regular.ttf', 'Abril Fatface', 'serif', 'heavy display serif, good in satin'),
    'cinzel': ('Cinzel[wght].ttf', 'Cinzel', 'serif', 'Roman capitals'),
    'caveat': ('Caveat[wght].ttf', 'Caveat', 'hand', 'quick handwriting'),
    'amatic-sc': ('AmaticSC-Bold.ttf', 'Amatic SC', 'hand', 'narrow hand-drawn capitals'),
    'patrick-hand': ('PatrickHand-Regular.ttf', 'Patrick Hand', 'hand', 'friendly handwriting'),
}
DEFAULT_FONT = 'great-vibes'
ALIGNS = ('center', 'left', 'right')
UNITS = 100.0          # one em of the font = this many SVG units (the converter scales to --size anyway)


class LetteringError(ValueError):
    pass


def font_path(font):
    """path of a font: an id of FONTS (or its name) or a font file"""
    key = (font or DEFAULT_FONT).strip()
    norm = key.lower().replace(' ', '-')
    if norm in FONTS:
        return os.path.join(FONT_DIR, FONTS[norm][0])
    for fid, (_f, name, _k, _n) in FONTS.items():
        if name.lower() == key.lower():
            return os.path.join(FONT_DIR, FONTS[fid][0])
    if os.path.isfile(key):
        return key
    raise LetteringError(f'Unknown font "{font}". Give one of: {", ".join(FONTS)}, or the path of a .ttf / .otf file')


def font_list():
    """the fonts that come with svg2pes, for the website: [{id, file, name, kind, note, weight}]"""
    out = []
    for fid, (file, name, kind, note) in FONTS.items():
        out.append(dict(id=fid, file=file, name=name, kind=kind, note=note,
                        weight=weight_range(os.path.join(FONT_DIR, file))))
    return out


def _open(font):
    from fontTools.ttLib import TTFont, TTLibError
    try:
        if isinstance(font, (bytes, bytearray)):
            return TTFont(io.BytesIO(bytes(font)), fontNumber=0, lazy=True)
        return TTFont(font_path(font), fontNumber=0, lazy=True)
    except (TTLibError, OSError, AssertionError, KeyError, ValueError) as e:
        if isinstance(e, LetteringError):
            raise
        raise LetteringError(f'Could not read the font file: {e}. Use a TrueType or OpenType font (.ttf or .otf)')


def weight_range(font):
    """(min, default, max) of a variable font's weight axis, or None"""
    try:
        t = font if hasattr(font, 'keys') else _open(font)
    except LetteringError:
        return None
    if 'fvar' not in t:
        return None
    for a in t['fvar'].axes:
        if a.axisTag == 'wght':
            return [a.minValue, a.defaultValue, a.maxValue]
    return None


# ----------------------------------------------------------------------------
# kerning: GPOS pair adjustment (format 1 and 2) and the old 'kern' table
# ----------------------------------------------------------------------------
def _kerning(t):
    """function (left glyph, right glyph) -> extra advance in font units"""
    pairs, classed = {}, []
    if 'GPOS' in t and t['GPOS'].table.LookupList:
        gpos = t['GPOS'].table
        kern_lookups = set()
        for fr in (gpos.FeatureList.FeatureRecord if gpos.FeatureList else []):
            if fr.FeatureTag == 'kern':
                kern_lookups.update(fr.Feature.LookupListIndex)
        for li in sorted(kern_lookups):
            lk = gpos.LookupList.Lookup[li]
            subs = lk.SubTable
            if lk.LookupType == 9:          # extension
                subs = [s.ExtSubTable for s in subs]
            for st in subs:
                if getattr(st, 'LookupType', 2) != 2 or not hasattr(st, 'Format'):
                    continue
                cov = st.Coverage.glyphs
                if st.Format == 1:
                    for i, first in enumerate(cov):
                        for rec in st.PairSet[i].PairValueRecord:
                            v = getattr(rec.Value1, 'XAdvance', 0) if rec.Value1 else 0
                            if v and (first, rec.SecondGlyph) not in pairs:
                                pairs[(first, rec.SecondGlyph)] = v
                elif st.Format == 2:
                    c1 = st.ClassDef1.classDefs if st.ClassDef1 else {}
                    c2 = st.ClassDef2.classDefs if st.ClassDef2 else {}
                    classed.append((set(cov), c1, c2, st.Class1Record))
    if 'kern' in t:
        for k in getattr(t['kern'], 'kernTables', []):
            for pair, v in getattr(k, 'kernTable', {}).items():
                pairs.setdefault(pair, v)

    def kern(a, b):
        if (a, b) in pairs:
            return pairs[(a, b)]
        for cov, c1, c2, recs in classed:
            if a in cov:
                try:
                    v = recs[c1.get(a, 0)].Class2Record[c2.get(b, 0)].Value1
                except IndexError:
                    continue
                x = getattr(v, 'XAdvance', 0) if v else 0
                if x:
                    return x
        return 0
    return kern


# ----------------------------------------------------------------------------
# text -> SVG
# ----------------------------------------------------------------------------
def text_svg(text, font=None, weight=None, align='center', line_gap=1.0, letter_space=0.0,
             colour='#000000'):
    """SVG text of the drawing and notes.

    text         : the words; a new line starts a new line of text ("\\n" typed on the
                   command line works too)
    font         : id of FONTS, a font file path, or the font file's bytes
    weight       : for variable fonts, 100 (thin) .. 900 (black); None = the font's own
    align        : center, left or right (for several lines)
    line_gap     : distance between lines, times the font's normal line distance
    letter_space : extra space between letters, in % of the font size
    colour       : the colour of the letters (the thread colour of the colour styles)
    """
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.boundsPen import ControlBoundsPen

    text = (text or '').replace('\r\n', '\n').replace('\r', '\n').replace('\\n', '\n')
    lines = [ln.rstrip() for ln in text.split('\n')]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    if not ''.join(lines).strip():
        raise LetteringError('Write some text first')
    if len(text) > 500:
        raise LetteringError('The text is too long (500 letters at most)')
    if align not in ALIGNS:
        raise LetteringError(f'align must be one of {", ".join(ALIGNS)}')
    colour = colour if isinstance(colour, str) and colour.startswith('#') and len(colour) in (4, 7) else '#000000'

    t = _open(font)
    upm = t['head'].unitsPerEm
    cmap = t.getBestCmap() or {}
    notes = []
    location = None
    wr = weight_range(t)
    if wr and weight is not None:
        w = float(weight)
        if not wr[0] <= w <= wr[2]:
            notes.append(f'This font goes from weight {wr[0]:g} to {wr[2]:g}: {w:g} was changed to the nearest.')
            w = min(max(w, wr[0]), wr[2])
        location = {'wght': w}
    elif weight is not None and not wr:
        notes.append('This font has one weight only: the weight setting is not used.')
    gs = t.getGlyphSet(location=location) if location else t.getGlyphSet()
    kern = _kerning(t)
    hhea = t['hhea']
    os2 = t['OS/2'] if 'OS/2' in t else None
    asc, desc, gap = hhea.ascent, hhea.descent, hhea.lineGap
    if os2 is not None and (os2.fsSelection & (1 << 7)):        # USE_TYPO_METRICS
        asc, desc, gap = os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap
    line_h = (asc - desc + max(gap, 0)) * float(line_gap)
    extra = float(letter_space) / 100.0 * upm
    space_w = gs[cmap[32]].width if 32 in cmap else upm * 0.3

    missing, placed = [], []                   # placed: per line [(glyph name, x)], width
    for ln in lines:
        x, prev, glyphs = 0.0, None, []
        for ch in ln:
            code = ord(ch)
            g = cmap.get(code)
            if g is None and ch == '\t':
                g = cmap.get(32)
            if g is None:
                if ch.isspace():
                    x += space_w; prev = None
                    continue
                # a letter the font lacks: try the other case before giving up
                alt = cmap.get(ord(ch.swapcase())) if len(ch.swapcase()) == 1 else None
                if alt is None:
                    if ch not in missing:
                        missing.append(ch)
                    prev = None
                    continue
                g = alt
            if prev is not None:
                x += kern(prev, g)
            glyphs.append((g, x))
            x += gs[g].width + extra
            prev = g
        placed.append((glyphs, x - extra if glyphs else 0.0))
    if missing:
        notes.append('The font has no ' + ' '.join(missing) + ': left out. Choose another font for these letters.')
    if not any(gl for gl, _w in placed):
        raise LetteringError('The font has none of these letters (' + ' '.join(missing[:12]) + '). Choose another font.')

    width = max(w for _g, w in placed)
    s = UNITS / upm
    paths = []
    xmin = ymin = float('inf'); xmax = ymax = float('-inf')
    for i, (glyphs, w) in enumerate(placed):
        dx = {'left': 0.0, 'center': (width - w) / 2, 'right': width - w}[align]
        base = i * line_h + asc
        for g, x in glyphs:
            pen = SVGPathPen(gs, ntos=lambda v: ('%.2f' % v).rstrip('0').rstrip('.'))
            # font units (y up) -> SVG units (y down)
            tp = TransformPen(pen, (s, 0, 0, -s, (dx + x) * s, base * s))
            gs[g].draw(tp)
            d = pen.getCommands()
            if not d:
                continue                      # space-like glyph
            bp = ControlBoundsPen(gs)
            gs[g].draw(bp)
            if bp.bounds:
                bx0, by0, bx1, by1 = bp.bounds
                xmin = min(xmin, (dx + x + bx0) * s); xmax = max(xmax, (dx + x + bx1) * s)
                ymin = min(ymin, (base - by1) * s); ymax = max(ymax, (base - by0) * s)
            paths.append(d)
    if not paths:
        raise LetteringError('The text has no visible letters')
    pad = UNITS * 0.05
    vb = (xmin - pad, ymin - pad, xmax - xmin + 2 * pad, ymax - ymin + 2 * pad)
    body = ''.join(f'<path d="{d}"/>' for d in paths)
    name = escape(' / '.join(ln for ln in lines if ln.strip()))[:120]
    svg = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<svg xmlns="http://www.w3.org/2000/svg" data-svg2pes="lettering" '
           'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
           f'viewBox="{vb[0]:.2f} {vb[1]:.2f} {vb[2]:.2f} {vb[3]:.2f}" '
           f'width="{vb[2]:.2f}mm" height="{vb[3]:.2f}mm">\n'
           f'<title>{name}</title>\n'
           # nonzero: overlapping parts of joined script letters are one shape, not holes;
           # the coloured letters on top, so the picture shows the thread colour
           f'<g inkscape:groupmode="layer" inkscape:label="outlines" id="outlines" fill="#000000" fill-rule="nonzero">{body}</g>\n'
           f'<g inkscape:groupmode="layer" inkscape:label="fills" id="fills" fill="{colour}" fill-rule="nonzero">{body}</g>\n'
           '</svg>\n')
    return svg, notes


def write_list(path=None):
    """fonts/fonts.json: the font list the website's text panel shows"""
    import json
    path = path or os.path.join(FONT_DIR, 'fonts.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(font_list(), f, indent=0)
        f.write('\n')
    return path


def write_svg(path, text, **kw):
    svg, notes = text_svg(text, **kw)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(svg)
    return notes


def add_arguments(ap, with_text=True):
    g = ap.add_argument_group('lettering (embroider text instead of a drawing)')
    if with_text:
        g.add_argument('--text', default=None,
                       help='embroider this text instead of a drawing (give no input file); '
                            '\\n starts a new line')
    g.add_argument('--font', default=DEFAULT_FONT,
                   help='font of --text: ' + ', '.join(FONTS) + ', or the path of any .ttf / .otf file '
                        '(default %(default)s)')
    g.add_argument('--text-weight', type=float, default=None,
                   help='weight of a variable font, 100 thin .. 900 black (default: the font\'s own)')
    g.add_argument('--text-align', choices=ALIGNS, default='center', help='alignment of several lines')
    g.add_argument('--line-gap', type=float, default=1.0, help='distance between lines of text, times normal')
    g.add_argument('--letter-space', type=float, default=0.0,
                   help='extra space between letters, %% of the font size (negative: closer)')
    g.add_argument('--text-color', default='#000000',
                   help='colour of the letters in the colour styles (cross-stitch, fills)')


def main(argv=None):
    ap = argparse.ArgumentParser(description='Text in a font -> SVG drawing for svg2pes.py')
    ap.add_argument('text', nargs='?', help='the text; \\n starts a new line')
    ap.add_argument('output', nargs='?', help='SVG file to write')
    ap.add_argument('--list', action='store_true', help='list the fonts that come with svg2pes')
    add_arguments(ap, with_text=False)
    a = ap.parse_args(argv)
    if a.list or not a.text:
        for f in font_list():
            w = f' (weight {f["weight"][0]:g}-{f["weight"][2]:g})' if f['weight'] else ''
            print(f'{f["id"]:18} {f["name"]:18} {f["kind"]:6} {f["note"]}{w}')
        return 0
    out = a.output or 'text.svg'
    try:
        notes = write_svg(out, a.text, font=a.font, weight=a.text_weight, align=a.text_align,
                          line_gap=a.line_gap, letter_space=a.letter_space, colour=a.text_color)
    except LetteringError as e:
        print('error:', e, file=sys.stderr)
        return 2
    for n in notes:
        print('note:', n)
    print('wrote', out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
