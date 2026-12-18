"""
Ready-made styles: tested combinations of options that give a good result together.

A style is a short name for a set of options (--style on the command line, the style
cards on the website). Every option a style does not name stays at its default, and any
option given by hand wins over the style. So

    python svg2pes.py rose.svg --style fluffy
    python svg2pes.py rose.svg --style fluffy --colors 6

are the same as writing all of the style's options out.

Each style says what input it is for: 'svg' (a drawing), 'chart' (a .xsd cross-stitch chart)
or 'text' (lettering from the text panel / --text; text can take every drawing style too).

    python presets.py        lists the styles and their options
"""

# id, name, what it looks like, input kind, options (by dest name)
# options shared by the styles for sale files (see the cross-sale styles below)
SALE = dict(mode='cross', cross=2.2, cross_passes='2', cross_overlap=0.0, cross_cover=0.6, shades='merge',
            cross_merge_de=12.0, cross_drop_white=True, cross_min_island=4, cross_max_trims=12, tie_len=1.0, drop_short=0.9)
SALE_OUTLINE = dict(SALE, mode='cross-outline', outline_match='off', outline_color='#3b3230', line='run',
                    stitch=2.5, min_stitch=1.0, min_drop=1.0, simplify=0.5, max_trims=18)


SKETCH = dict(mode='both', clean_svg=True, colors=5, hand_style='hatch', spacing=0.75, hand_stitch=2.5,
              travel_under='short', white_inside='empty', outline_match='off', outline_color='#3b3230', line='run',
              stitch=2.2, min_stitch=1.0, min_drop=1.0, simplify=0.06, smooth=14.0, tol=0.07, pearl=0,
              tie_len=1.0, drop_short=0.9, max_trims=20,
              # the lines as drawn in the SVG (no merged blobs, dark shades not turned into lines),
              # smooth curves through them; tiny ink bits under 0.6 mm2 / 1.5 mm still go
              clean_ink='keep', clean_dark='drop', clean_ink_area=0.6, clean_ink_size=1.5, line_curve=True,
              # three weights of line as in the drawing: fine details once, contours twice, shadows bean stitch
              line_weights=True)

# sketch-mixed: a piece of one colour with a wide part (5 % of the long side wide) this big, percent of
# the design, is cross-hatched; the others (flowers, leaves) soft tatami
XHATCH_AREA = 3.5

# botanical sketch (botanical.py): her six rose threads, lines 0.6-2.5 mm by the curve, simplified 0.1 mm
BOTANICAL = dict(mode='botanical', colors=6, stitch=2.5, min_stitch=0.6, min_drop=0.6, simplify=0.1, tol=0.05,
                 bridge=1.5, min_piece=1.5, max_trims=20, tie_len=1.0, drop_short=0.6)

# lettering (the text panel / --text): words are joined inside, a trim between words
TEXT = dict(mode='outlines', bridge=1.0, min_piece=0.2)

STYLES = [
    dict(id='text-satin', kind='text', name='Satin letters',
         about='Classic machine lettering: every stroke of the letters is a satin column as wide as the stroke, '
               'following it round the curves, with smooth edges and the thick and thin of the font (hairlines '
               'a fine satin cord); a running-stitch underlay underneath. Bold fonts, too wide for satin columns, '
               'are filled with satin or tatami instead. A trim only between words.',
         options=dict(TEXT, line='letter', blob_width=3.5, passes=2, line_curve=True, pearl=0.0)),
    dict(id='text-outline', kind='text', name='Outlined letters',
         about='Running stitch round every letter, sewn twice so the outline is bold; a trim between words.',
         options=dict(TEXT, passes=2)),
    dict(id='text-line', kind='text', name='One line through the letters',
         about='A single smooth running-stitch line along the middle of every stroke, like handwriting '
               'with a pen. Best with thin script fonts (Sacramento, Allura, Great Vibes).',
         options=dict(TEXT, blob_width=6.0, line_curve=True, stitch=2.0, min_stitch=0.8)),
    dict(id='lines', kind='svg', name='Line drawing',
         about='Running stitch along the black lines, no jumps. Light and quick, like a pen drawing.',
         options=dict(mode='outlines')),
    dict(id='bold-lines', kind='svg', name='Bold lines (redwork)',
         about='Every line sewn exactly twice in the same holes, so all lines are equally bold.',
         options=dict(mode='outlines', passes=2)),
    dict(id='lines-filled', kind='svg', name='Lines and solid black',
         about='Running-stitch lines; wide black areas filled with satin or tatami.',
         options=dict(mode='outlines', fill='auto')),
    dict(id='filigree', kind='svg', name='Filigree',
         about='Airy open satin along the lines, small dots as star pearls. For scrolls and thin line art.',
         options=dict(mode='outlines', line='filigree', passes=2)),
    dict(id='painted', kind='svg', name='Painted, with outline',
         about='Soft long-and-short colour over a light base, then the black lines in running stitch.',
         options=dict(mode='both', white_inside='sew', hand_style='longshort', base='light')),
    dict(id='fluffy', kind='svg', name='Fluffy fill, chain outline',
         about='Dense fluffy satin colour with ragged fur-like edges, outlined in chain stitch; '
               'black areas in fluffy black satin.',
         options=dict(mode='both', white_inside='sew', hand_style='satin', hand_stitch=4.0, base='light', random_satin='strong',
                      line='chain', line_width=1.0, fill='auto')),
    dict(id='colour-only', kind='svg', name='Colour only, no outline',
         about='Soft long-and-short colour over a light base; the black lines and spots are covered by the '
               'colour around them.',
         options=dict(mode='handfill', white_inside='sew', hand_style='longshort', base='light', under_lines='fill')),
    dict(id='crewel', kind='svg', name='Crewel',
         about='Long-and-short stitches following the shapes, French knots in round centres, '
               'stem-stitch outlines. Takes a minute or two.',
         options=dict(mode='crewel', base='light')),
    dict(id='textured', kind='svg', name='Textured fill, darker ribs',
         about='Tatami and fishbone, like shop-bought autumn pumpkin designs: every part between the lines (each '
               'lobe of a pumpkin) in machine tatami, straight rows across it, 3 mm stitches whose ends make an '
               'even brick texture, clean edges; leaves with a vein down the middle in fishbone, the stitches '
               'slanting from both edges to the vein, towards the tip; the lines inside as a fine running stitch in '
               'a darker shade of the colour they lie on (bold strokes as one centre line); no line round the outside.',
         options=dict(mode='crewel', base='light', crewel_flow='across', crewel_knots=False, crewel_pattern='none',
                      crewel_rows=0.25, crewel_stitch=3.0, crewel_tatami=True, crewel_leaves='fishbone',
                      crewel_fuzz=0.0, outline_match='darker', crewel_outer=False, line='run', blob_width=4.0)),
    dict(id='jacobean-shaded', kind='svg', name='Jacobean, shaded',
         about='Like machine Jacobean crewel work: every part in dense long-and-short of two or three tones of its '
               'colour blended into each other (a deep, ragged edge on a petal, the main tone, a light heart), '
               'leaves deeper on one side of the vein, the stitches slanting to the vein; the lines inside as stem '
               'stitch in a darker shade of their colour, no black outline round the outside. Takes a minute or two.',
         options=dict(mode='crewel', base='light', crewel_shade=3, crewel_knots=False, crewel_pattern='none', crewel_leaves='fishbone',
                      outline_match='darker', crewel_outer=False, line='run')),
    dict(id='jacobean', kind='svg', name='Decorative fillings (à la Jacobean)',
         about='Every thread colour in its own filling (trellis, seeding, brick, waves, knots...): '
               'all areas of one colour look the same, the colours differ. Satin outlines.',
         options=dict(mode='jacobean')),
    dict(id='cross', kind='svg', name='Cross-stitch',
         about='The colours as a grid of bold machine crosses, 2 mm each.',
         options=dict(mode='cross', white_inside='sew')),
    dict(id='cross-big', kind='svg', name='Big crosses',
         about='Machine cross-stitch with 3 mm crosses: bold and simple, quick to sew.',
         options=dict(mode='cross', white_inside='sew', cross=3)),
    dict(id='cross-small', kind='svg', name='Small crosses',
         about='Machine cross-stitch with 1.5 mm crosses: more detail, lighter crosses.',
         options=dict(mode='cross', white_inside='sew', cross=1.5)),
    dict(id='cross-outline', kind='svg', name='Cross-stitch with outline',
         about='The lines of the drawing in triple running stitch (fine stem stitch on crosses under 2 mm), each in '
               'a darker shade of the colour it lies on (dark green on green, dark pink on pink), sewn after all the '
               'crosses: stop the machine there to leave the outline out.',
         options=dict(mode='cross-outline', white_inside='sew', outline_match='darker', line='triple')),
    # for selling files to people with a home single-needle machine (4x4" hoop): few threads, a
    # light double cross, no specks, one outline thread (cross_batch.py --sale checks every file)
    dict(id='cross-sale', kind='svg', name='Cross-stitch for sale',
         about='Light double crosses of 2.2 mm, threads closer than a buyer can tell merged, no crosses in white '
               '(the fabric shows), no single-cross specks: few stitches, thread changes and trims.',
         options=SALE),
    dict(id='cross-sale-outline', kind='svg', name='Cross-stitch for sale, with outline',
         about='As "Cross-stitch for sale", then all the lines in one dark graphite running stitch, smoothed, '
               'sewn last.',
         options=SALE_OUTLINE),
    dict(id='cross-sale-half', kind='svg', name='Half and full crosses, with outline',
         about='As "Cross-stitch for sale, with outline", but the light, pastel and grey colours (leaves, shadows, '
               'haze) are half crosses and only the strong colours full crosses: depth, about half the stitches.',
         options=dict(SALE_OUTLINE, cross_half='auto')),
    dict(id='sketch', kind='svg', name='Sketch (engraving and watercolour)',
         about='For engraving-like drawings with watercolour: the drawing is cleaned for a small hoop (no white, '
               'no tiny hatching or specks, a line round rose buds), the colours as light airy hatching, then all '
               'the lines in one dark graphite running stitch, in three weights as drawn: fine details sewn once, '
               'the main contours twice, the wide shadow strokes in bean stitch. Few stitches, 5 threads plus the line.',
         options=SKETCH),
    dict(id='sketch-tatami', kind='svg', name='Sketch, soft tatami',
         about='As "Sketch", with a soft tatami (rows 0.55 mm) under the hatching: the colours are solid and '
               'velvety, no stripes in the roses. About 1.5 times the stitches of "Sketch".',
         options=dict(SKETCH, base='light', base_spacing=0.55, base_inset=0.2)),
    dict(id='sketch-crosshatch', kind='svg', name='Sketch, cross-hatching',
         about='As "Sketch", with the colours hatched twice, at +45 and -45 degrees, rows 1.1 mm apart: '
               'looks like light cross-stitch, with smooth edges.',
         options=dict(SKETCH, angle=45.0, spacing=1.1, base='light', base_angle=-45.0, base_spacing=1.1)),
    dict(id='sketch-mixed', kind='svg', name='Sketch, small crosses and soft tatami',
         about='"Sketch" with the colours of the big areas (background, big washes) in machine cross stitch with '
               'small 1.5 mm crosses (as "Small crosses"; in a bigger hoop the crosses grow with the design, so it '
               'looks the same), and the other colours (flowers, leaves, buds) in the soft tatami of '
               '"Sketch, soft tatami": one file with both looks.',
         options=dict(SKETCH, base='light', base_spacing=0.55, base_inset=0.2, crosshatch_area=XHATCH_AREA,
                      crosshatch_cross=1.5, crosshatch_cross_ref=95.0)),
    dict(id='botanical-sketch', kind='svg', name='Botanical sketch',
         about='An airy botanical drawing in thread: every shape of the drawing kept, the colours as light hatching '
               'along the form of each part (leaves at an angle to their vein, petals fanned out from the flower '
               'centre), dense only in the shadows, cross-hatched in the deepest ones, a third of the fabric left open; '
               'the lines one fine smooth running stitch in a darker shade of the colour they lie on. Six threads: '
               'Burgundy, Antique Rose, Powder Pink, Dark Olive, Pale Sage, Warm Taupe.',
         options=BOTANICAL),
    dict(id='cross-lines', kind='svg', name='Lines of crosses',
         about='Only the lines of the drawing, one cross wide.',
         options=dict(mode='cross-lines')),
    dict(id='lace', kind='svg', name='Lace',
         about='See-through tied diamond net in the colour areas, cord along the lines, '
               'big and small pearls round the edge. Sew on water-soluble stabiliser.',
         options=dict(mode='lace', white_inside='sew')),
    # cross-stitch charts (.xsd)
    dict(id='chart-cross', kind='chart', name='Cross-stitch',
         about='One bold machine cross per chart cell.',
         options=dict(mode='cross', chart_style='cross')),
    dict(id='chart-satin', kind='chart', name='Satin and tatami',
         about='Cells of one colour merged into smooth areas, sewn as a dense machine fill.',
         options=dict(mode='cross', chart_style='satin')),
    dict(id='chart-stem', kind='chart', name='Stem stitch, hand look',
         about='Stem-stitch lines and a light sparse fill, like hand embroidery.',
         options=dict(mode='cross', chart_style='stem')),
]
BY_ID = {s['id']: s for s in STYLES}
DEFAULT = {'svg': 'lines', 'chart': 'chart-cross', 'text': 'text-satin'}
# options a style never changes: they belong to the file, the hoop or the shop, not to the look
KEEP = {'layer', 'fills_layer', 'size', 'hoopings', 'tiles', 'hoop', 'threads', 'chart_region', 'chart_erase',
        'outline_source', 'area_style',
        'patch', 'patch_base', 'patch_back', 'patch_shape', 'patch_color', 'patch_border_color', 'patch_margin', 'patch_border'}


def names():
    return [s['id'] for s in STYLES]


def options(style):
    """the options of a style: {dest: value}. Unknown style -> ValueError"""
    if style not in BY_ID:
        raise ValueError(f'unknown style "{style}": choose from {", ".join(names())}')
    return dict(BY_ID[style]['options'])


def help_text():
    return ('ready-made style, a tested set of options; options given by hand win over it: '
            + '; '.join(f'{s["id"]} = {s["name"].lower()}' + (' (.xsd charts)' if s['kind'] == 'chart' else ' (text)' if s['kind'] == 'text' else '')
                        for s in STYLES))


def web_list():
    """the styles as the website shows them"""
    return [dict(id=s['id'], kind=s['kind'], name=s['name'], about=s['about'], options=dict(s['options']))
            for s in STYLES]


def check():
    """every style names only real options with allowed values (used by the tests)"""
    import svg2pes
    acts = {a.dest: a for a in svg2pes.build_parser()._actions}
    for s in STYLES:
        assert s['kind'] in DEFAULT, s['id']
        for k, v in s['options'].items():
            assert k in acts and k not in KEEP, (s['id'], k)
            a = acts[k]
            assert not a.choices or v in a.choices, (s['id'], k, v)


if __name__ == '__main__':
    for s in STYLES:
        opts = ' '.join(f'--{k.replace("_", "-")} {v}' for k, v in s['options'].items())
        print(f'{s["id"]:14} {s["kind"]:5} {s["name"]}\n{"":20} {opts}\n{"":20} {s["about"]}')
