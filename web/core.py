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
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chart  # noqa: E402
import crewel  # noqa: E402
import jacobean  # noqa: E402
import crossstitch  # noqa: E402
import handfill  # noqa: E402
import lace  # noqa: E402
import botanical  # noqa: E402
import pesio  # noqa: E402
import raster  # noqa: E402
import svg2pes  # noqa: E402
import layers as layerfix  # noqa: E402
import common  # noqa: E402
import hooping  # noqa: E402
import tiles  # noqa: E402
import patch  # noqa: E402
import presets  # noqa: E402
import cfpack  # noqa: E402
import parts  # noqa: E402
import cleanup  # noqa: E402
import threads as threadlib  # noqa: E402
import lettering  # noqa: E402
import strokes  # noqa: E402

LIMITS = {'size_mm': 300.0, 'size_mm_hoopings': 600.0, 'ppmm': 30.0}


class UserError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# options that are internal to the CLI and never shown in the form
HIDDEN = {'help', 'area_style', 'extra_silhouette', 'input', 'output', 'preview', 'no_preview', 'preview_plain', 'realistic', 'save_layers', 'format',
          'hoop', 'fit_hoop',   # the hoop comes from the page's hoop picker; fit_hoop is CLI only
          'cf_pack', 'cf_formats', 'cf_title',   # the page has its own Creative Fabrica pack panel
          'thread_order',   # the page changes the sewing order of the result (reorder)
          'bs_tone',   # a picture on the computer: command line only
          'text', 'font', 'text_weight', 'text_align', 'line_gap', 'letter_space', 'text_color',   # the page's Text panel
          'fit_jobs',   # processes: command line only (the page runs one Python)
          'upscayl', 'trace_colors', 'retrace', 'as_drawn', 'sketch_lines',   # picture input (lineart): command line only
          'style'}  # the page sets a style's options itself (style cards, presets.py)
# shown at the top of the form under the style cards, in this order: what every style needs
# (the size, the hoop, how many threads). Everything else, the mode included, is fine-tuning
# under "advanced": a ready-made style (presets.py) sets it.
PRIMARY = ['size', 'patch', 'patch_base', 'patch_shape', 'patch_color', 'patch_border_color', 'patch_back', 'hoopings', 'tiles', 'colors', 'shades', 'crewel_colors', 'jacobean_colors', 'threads']
# options used by both modes; handfill options come from handfill.OPTION_DESTS,
# everything else belongs to the outlines mode (the form hides the other mode's fields)
SHARED = {'mode', 'size', 'ppmm', 'threads', 'random_satin', 'random_satin_seed'}
# display names for choice values
CHOICE_LABELS = {
    'threads': {'design': 'design colours (no brand)',
                'madeira-polyneon': 'Madeira Polyneon 40 (polyester)',
                'madeira-rayon': 'Madeira Classic Rayon 40',
                'floriani': 'Floriani Polyester',
                'brother': 'Brother Embroidery Thread',
                'isacord': 'Isacord Polyester 40',
                'dmc': 'DMC embroidery floss (hand-embroidery numbers)'},
    'chart_style': {'cross': 'machine cross-stitch, one cross per cell',
                    'satin': 'satin and tatami: dense machine fill, thin lines as narrow satin',
                    'stem': 'stem stitch and a light sparse fill, like hand embroidery'},
    'shades': {'blend': 'keep them as blends of two kept threads', 'merge': 'use the nearest kept thread'},
    'chart_blends': {'split': 'split: sew both threads (like a hand blend)', 'mixed': 'mixed: one thread of the mixed colour'},
    'mode': {'outlines': 'outlines: running stitch along the outlines layer',
             'handfill': 'colour hand-style fill from the fills layer',
             'both': 'fill and outline: colours first, then outlines on top',
             'cross': 'machine cross-stitch from the fills layer',
             'cross-outline': 'cross-stitch and outline: crosses first, then outlines on top',
             'cross-lines': 'outlines only, as lines of crosses',
             'crewel': 'crewel: long-and-short along the form, knots, stem-stitch outlines',
             'jacobean': 'à la Jacobean: every colour in its own stitch (trellis, seeding, brick, fishbone, knots...)',
             'lace': 'lace: tied diamond net, cord border, big and small pearls along the edge',
             'botanical': 'botanical sketch: light hatching along each form, smooth lines in a darker shade of each colour'},
    'bs_outline': {'local': 'each line in the next darker thread of the colour it lies on',
                   'one': 'all lines in the outline colour'},
    'lace_border': {'auto': 'auto: triple-stitch cord for a simple frame, beads for drawings',
                    'filigree': 'filigree satin: swells in the middle, sharp points at the ends',
                    'beads': 'beads: the lines as strings of star-stitch beads',
                    'triple': 'triple-stitch cord', 'satin': 'narrow satin cord', 'run': 'running stitch',
                    'none': 'none'},
    'pearl_pattern': {'alternate': 'big and small in turn', 'even': 'all the same size'},
    'pearl_rows': {'auto': 'auto: outside the border',
                   'both': 'inside and outside the border', 'inner': 'inside only',
                   'outer': 'outside only', 'none': 'no pearls'},
    'crewel_flow': {'colours': 'colour borders', 'lines': 'lines of the drawing too',
                    'across': 'across every part between the lines'},
    'crewel_leaves': {'off': 'like the rest', 'fishbone': 'fishbone'},
    'crewel_pattern': {'auto': 'auto: a different filling for each large area, seeding for small ones',
                       'trellis': 'trellis (tied with crosses) everywhere it fits',
                       'lattice': 'lattice tied with French knots everywhere it fits',
                       'brick': 'brick (small satin blocks) everywhere it fits',
                       'seeding': 'seeding everywhere it fits', 'none': 'none: long-and-short everywhere'},
    'jacobean_by': {'colour': 'by colour: every area of one colour the same filling, each colour its own',
                    'part': 'by part: every part its own filling, neighbouring parts different'},
    'jacobean_outline': {'satin': 'bold lines filled with satin, thin lines as running stitch',
                         'filigree': 'filigree satin: swells in the middle, sharp points at the ends',
                         'stem': 'stem stitch along the lines', 'none': 'not sewn'},
    'cross_passes': {'auto': 'by cross size: bold from 2 mm, light below', '4': 'bold: each arm sewn 3 times, like floss',
                     '2': 'light: each arm once'},
    'cross_background': {'auto': 'only where enclosed by the design', 'sew': 'sew them all'},
    'white_inside': {'empty': 'not sewn: bare fabric shows there',
                     'sew': 'sewn in white thread'},
    'under_lines': {'empty': 'not sewn: bare fabric shows there',
                    'fill': 'covered by the colour around them'},
    'base': {'none': 'none: only the hand stitches (fabric shows between them)',
             'light': 'light base: rows 0.55 mm under the hand stitches',
             'dense': 'dense base: rows 0.35 mm, like tatami, fabric fully covered'},
    'outline_match': {'off': 'off: all outlines in the outline thread colour',
                      'same': 'same thread as the area, no extra thread change',
                      'darker': 'a darker shade of the area thread (one more thread change per colour)'},
    'base_tone': {'same': 'same thread as the hand stitches',
                  'lighter': 'a lighter shade (one more thread per colour)',
                  'darker': 'a darker shade (one more thread per colour)'},
    'hand_style': {'hatch': 'hatching: sparse light rows',
                   'longshort': 'long-and-short, like hand embroidery',
                   'satin': 'hand satin, denser'},
    'patch_base': {'stitched': 'stitched background (tatami)', 'fabric': 'fabric, sewn on as appliqué',
                   'hooped': 'fabric in the hoop: only the design and the border'},
    'patch_shape': {'outline': 'the outline of the design', 'circle': 'circle', 'oval': 'oval',
                    'rectangle': 'rectangle with rounded corners'},
    'outline_source': {'auto': 'auto', 'strokes': 'stroked lines', 'ink': 'near-black fills',
                       'edges': 'borders between colours'},
    'random_satin': {'off': 'off, smooth machine satin', 'light': 'light: slightly uneven edges',
                     'medium': 'medium: ragged edges, split long stitches',
                     'strong': 'strong: fluffy, like fur or feathers'},
    'fill': {'none': 'none, outlines only', 'auto': 'auto: satin or tatami',
             'satin': 'satin', 'tatami': 'tatami',
             'contour': 'contour (follows the shape)', 'spiral': 'spiral', 'waves': 'waves',
             'grid': 'grid', 'circles': 'circles', 'light': 'light sparse', 'applique': 'appliqué'},
    'line': {'run': 'running stitch', 'triple': 'triple stitch', 'stem': 'stem stitch, like a twisted cord',
             'chain': 'chain stitch: a row of small loops', 'satin': 'narrow satin',
             'satin-var': 'variable-width satin', 'letter': 'lettering satin: as wide as each stroke', 'filigree': 'filigree: sparse satin, like in scrolls',
             'taper': 'tapered satin: dense, swells in the middle, sharp points at the ends',
             'zigzag': 'zigzag', 'feather': 'feather stitch',
             'blanket': 'blanket stitch', 'wave': 'wave'},
}
# form labels and hints; options without a label here show their --help text
CHOICE_LABELS['cross_small_line'] = {'same': 'the same as the line style', **CHOICE_LABELS['line']}

LABELS = {
    'threads': ('Thread brand', 'Every colour is replaced by the nearest thread of this brand. Its number and name go into '
                'the PES thread list, and the page lists the threads to buy. The colours on screen are approximate: '
                'check a real shade card'),
    'mode': ('What to embroider', 'The colour fill is sewn with soft slanted stitches; in "fill and outline" mode the outlines go '
             'on top in a separate thread. Cross-stitch turns the fills layer into a grid of crosses; '
             '"outlines only, as lines of crosses" sews just the drawing\'s lines, one cross wide, in the outline colour. '
             'Crewel lays long-and-short stitches along the shapes (petals towards the centre, leaves '
             'lengthwise), knots in round centres, outlines in stem stitch. Crewel takes a minute or two. '
             'Crewel with the "Jacobean, shaded" style shades every part in two or three tones of its colour. '
             'Decorative fillings (à la Jacobean) sews every part of the drawing in its own filling (trellis, lattice, seeding, brick, '
             'fishbone, chevron, French knots, long-and-short, satin...), neighbouring parts always different. '
             'Lace fills the colour areas with a light see-through diamond net tied at every other crossing, '
             'sews the outlines as a cord and frames the design with big and small star-stitch pearls'),
    'layer': ('SVG layer', 'Which layer to take the outlines from'),
    'outline_source': ('Make missing outlines from',
                       'Only used when the SVG has no "outlines" layer. Auto: stroked lines if there are any, '
                       'otherwise near-black fills, otherwise the borders between colours'),
    'size': ('Size, mm', 'Long side of the design'),
    'hoopings': ('Bigger than the hoop: sew in several hoopings',
                 'The design (its long side is the size above) is cut into parts that fit the hoop, one PES file '
                 'per hooping, with a printable plan: sewing order, where the hoop goes, and a check of the '
                 'position at the start of every next part'),
    'tiles': ('Bigger than the hoop: separate squares, joined by hand',
              'The design (its long side is the size above) is cut into equal squares, each embroidered on its own '
              'piece of fabric (A1, A2 ... with a stitched cut line and seam line), then sewn together by hand like '
              'a quilt. ZIP with one PES file per square and a printable assembly plan'),
    'patch': ('Make it a patch',
              'A stitched background under the design and a wide satin border round it, ready to cut out and sew '
              'or iron on. The size above is then the size of the whole patch'),
    'patch_base': ('Patch made of',
                   'Fabric: the machine sews a placement line and stops (lay the fabric), sews the tack-down and '
                   'stops (trim the fabric close to it), then the design and the border. Fabric in the hoop: only '
                   'the design and the border are sewn'),
    'patch_back': ('Cover the back of the patch',
                   'The machine stops before the border: slide a piece of felt or fabric under the hoop, and the '
                   'border sews through it. Afterwards trim it along the border: the back is neat and soft'),
    'patch_shape': ('Patch shape', 'The outline of the design with rounded corners, or a circle, oval or rectangle'),
    'patch_color': ('Patch background colour',
                    'The background thread, or the colour of your fabric (placement and tack-down are sewn in it). '
                    'auto = cream under a dark design, navy under a light one'),
    'patch_border_color': ('Patch border thread', 'auto = the darkest thread of the design; or pick a colour'),
    'patch_margin': ('Patch: space round the design, mm', 'Free background between the design and the border'),
    'patch_border': ('Patch: border width, mm', 'Width of the satin edge'),
    'tile_seam': ('Seam allowance of the squares, mm',
                  'Separate squares: the cut line is stitched this far outside the seam line; the label sits in it'),
    'hoop_margin': ('Free margin in the hoop, mm',
                    'Space left on every side of each part, so the design can be moved on the machine screen onto '
                    'the marks of the previous part'),
    'hoop_overlap': ('Overlap between parts, mm',
                     'Several hoopings, modes without crosses: how far each part reaches past the seam'),
    'bridge': ('Longest bridge, mm',
               'Separate pieces are joined by stitches no longer than this. '
               'Over 100 means no jumps at all; 1.5 keeps only invisible bridges'),
    'stitch': ('Stitch length, mm', 'Longest running stitch'),
    'min_stitch': ('Min. stitch on curves, mm', 'On bends the stitch gets shorter, down to this length'),
    'min_drop': ('Merge stitches shorter than, mm', 'Short stitches are merged when this does not spoil the shape'),
    'tol': ('Accuracy on curves, mm', 'How far a stitch may stray from the line'),
    'blob_width': ('Blobs wider than, mm', 'Black blobs wider than this are stitched around their outline'),
    'speck': ('Drop specks smaller than, mm', ''),
    'spur': ('Drop spurs shorter than, mm', ''),
    'min_piece': ('Drop pieces shorter than, mm', ''),
    'smooth': ('Line smoothing', ''),
    'line_curve': ('Lines close to the drawing', 'Light smoothing and a smooth curve through the line instead of strong smoothing'),
    'ppmm': ('Raster resolution, px/mm', 'Higher is more accurate but slower'),
    # fill mode
    'fill': ('Fill for black blobs', 'Auto: satin for narrow areas, tatami for wide ones; appliqué with machine stops'),
    'satin_max': ('Satin no wider than, mm', 'Wider areas get tatami'),
    'density': ('Tatami / satin row spacing, mm', 'Distance between the rows of tatami and satin: blocks given Tatami or '
                'Satin in Stitch styles, and satin / tatami fills. Smaller = denser (0.4 is a usual machine tatami)'),
    'tatami_stitch': ('Tatami stitch, mm', ''),
    'pull_comp': ('Pull compensation, mm', ''),
    'underlay': ('Underlay', 'Underlay below satin and tatami'),
    'line': ('Line style', 'How to sew the lines of the drawing'),
    'pearl': ('Pearls up to, mm', 'Small round dots up to this diameter are sewn as a star, not outlined. 0: off'),
    'passes': ('Passes per line', '1: once where possible, repeated only where the route needs it. '
               '2: like redwork, every line exactly twice in the same holes, all lines equally bold'),
    'line_weights': ('Three line weights', 'Fine detail lines (hatching, veins, short strokes) sewn once where the '
                     'route allows, main contours there and back (two threads), wide shadow strokes of the drawing in '
                     'bean stitch (three threads)'),
    'line_width': ('Line width, mm', 'For satin, zigzag and decorative stitches'),
    'deco_step': ('Pattern step, mm', 'For zigzag, feather, blanket and wave'),
    'pattern_spacing': ('Pattern fill spacing, mm', 'Distance between lines of waves, grid, circles and light fill'),
    'applique_min': ('Appliqué from, mm²', 'Smaller areas are sewn in satin'),
    'no_underlay': ('No underlay', 'Do not sew underlay below satin and tatami'),
    # hand-stitch fill mode (handfill.py)
    'fills_layer': ('Fills layer', 'Coloured areas, usually "fills"'),
    'colors': ('Thread colours', 'Similar shades are merged into this many colours. Cross-stitch charts (.xsd): '
               'starts at the number of threads in the chart; with fewer threads the colours that lose their '
               'thread are made as blends of two kept threads (see "Colours without their own thread")'),
    'shades': ('Colours without their own thread', 'Machine cross-stitch, when there are fewer threads than colours. '
               'Blend: such a colour is made of two kept threads, both sewn over the same crosses (2 passes each), '
               'or for a shade close to one thread, every other cross in that thread alone. No extra thread changes: '
               'every thread is still sewn once. Nearest: the colour takes the closest kept thread'),
    'hand_style': ('Stitch style', 'All styles are soft, not a dense machine fill'),
    'angle': ('Stitch angle, °', 'From horizontal. Plus: slanting right to left (top of the stitch on the left, like \\), '
              'minus: the other way (/)'),
    'spacing': ('Row spacing, mm', 'Empty: by stitch style (1 / 0.6 / 0.45)'),
    'hand_stitch': ('Stitch length, mm', 'Empty: by stitch style (3 / 4.5 / 6)'),
    'jitter': ('Stitch irregularity', 'From 0 to 0.6. Empty: by stitch style'),
    'white_inside': ('White inside the drawing', 'Painterly drawings often leave white paper between the '
                     'strokes (a flower centre of small dashes, a white petal). Not sewn, it shows as holes and '
                     'scattered specks; sewn in white thread, the stitching is even. White open to the outside '
                     'is never sewn. Tap the white swatch of the result to pick another thread'),
    'under_lines': ('Black lines and spots of the drawing', 'This mode sews only the coloured areas, so the black '
                    'lines and spots of the outlines layer (leopard spots, thick lines) leave holes and gaps. '
                    '"Covered" lets the colours around them grow in, so the whole shape is stitched'),
    'base': ('Base layer under the stitches', 'A smooth fill in the same direction is sewn first under '
             'each colour, so the fabric does not show between the hand-style or crewel stitches; the stitches '
             'on top give the texture. Crewel: the base follows the same curved direction as the long-and-short'),
    'base_tone': ('Base thread', 'Same: no extra thread changes. A lighter or darker shade adds depth, '
                  'like painted shading, but every colour gets one more thread change'),
    'base_angle': ('Base direction, °', 'Empty: the same as the stitch angle'),
    'base_spacing': ('Base (soft tatami) row spacing, mm', 'Empty: by base type (0.55 / 0.35)'),
    'base_inset': ('Base inset from the edge, mm', 'The base stays inside each colour by this much, '
                   'so the hand stitches cover its border'),
    'min_area': ('Remove specks smaller than, mm²', 'They merge into the neighbouring colour'),
    'grow': ('Close gaps between colours up to, mm', ''),
    'max_connect': ('Join pieces with a stitch when closer than, mm', 'Further apart: jump with trim'),
    'outline_color': ('Outline thread colour', 'As #rrggbb, e.g. #000000 (black) or #5a3b2e'),
    'outline_match': ('Outline in the colour of its area', 'Instead of one black thread, every piece of a line '
                      'is sewn in the thread of the colour area it lies in or borders: green on the green leaf, '
                      'pink on the pink petal. Same: sewn right after that colour with the same thread, no extra thread '
                      'change; choose a bold line style (triple, chain) so it stands out. Darker: one more thread '
                      'change per colour'),
    'hidden_travel': ('Travel under later colours',
                      'Pieces of one colour are joined by stitches that a later colour covers. '
                      'Without this there will be jumps with trims'),
    # machine cross-stitch mode (crossstitch.py)
    'cross': ('Cross size, mm', 'Grid step: one cross per cell. 2 mm gives about 47 crosses across a 4x4" hoop'),
    'cross_passes': ('Cross thickness', 'How many times each arm is covered. The thread travels only along the '
                     'arms of crosses, so no travel lines are visible'),
    'cross_small_line': ('Outline on small crosses', 'With crosses under 2 mm the outline is sewn in this '
                         'stitch instead of the line style, so a fine line goes with fine crosses'),
    'cross_overlap': ('Cross overlap, mm', 'Bold crosses: every cross reaches this far past its cell, so neighbouring crosses '
                      'overlap and the fabric pulling in does not open thin bare lines between them. 0: exactly on the grid. '
                      'Light crosses are always sewn exactly on the grid'),
    'cross_min_stitch': ('Shortest stitch, mm', 'No stitch inside the crosses is shorter than this: very short stitches '
                         'break and knot the thread. 0: keep them'),
    'cross_background': ('White and background crosses', 'Crosses in white or in the background colour of the drawing look '
                         'like the fabric. Auto: sewn only where crosses of other colours enclose them (a white eye, a '
                         'highlight); sew: all of them'),
    'cross_spread': ('Wider legs, mm', 'Bold crosses: the three passes of each leg lie side by side this far '
                     'apart, so less fabric shows (at most 1/5 of the cross size). 0: all passes in the same holes'),
    'cross_order': ('Cross order', 'Rows: row by row, the "/" legs along a row and straight back along it the "\\" '
                    'legs on top, like hand cross-stitch: the fabric is pulled evenly and the crosses keep to the grid. '
                    'Cells: each cross finished before the next'),
    'cross_underlay': ('Underlay "+" under every cross', 'A small plus in the same colour under each cross covers the '
                       'fabric left bare at the middles of the cell edges. About 45% more stitches'),
    'cross_cover': ('Cross when cell is filled at least', 'Share of a grid cell, 0..1, that must be coloured to get a cross'),
    'cross_travel': ('Hidden travel up to, mm', 'Separate pieces of one colour are joined under crosses of a colour '
                     'sewn later. Farther apart: jump with trim. 0: always trim. Outlines as crosses: gaps up to '
                     'this are closed with extra crosses when there would be more trims than allowed'),
    'max_trims': ('Most trims', 'Painterly drawings break into many small pieces; each piece that hidden travel '
                  'cannot reach costs a jump with trim. When a design needs more than this, small pieces (up '
                  'to 30 mm²) are merged into the colour around them, never a whole colour; with an outline on '
                  'top, the trims left over cut its long straight bridges, so they do not show as lines. 0: no limit'),
    'cross_max_trims': ('Most trims', 'When a design needs more jumps with trims, travel is hidden further '
                        'and then small pieces are merged until it fits. 0: no limit'),
    'chart_colors': ('Sew the chart with threads', 'Cross-stitch charts (.xsd) only: this many of the chart\'s '
                     'threads are kept, chosen so that every colour of the chart stays as close as possible; the '
                     'others are made as blends of two kept threads. Starts at the number of threads in the chart'),
    'chart_style': ('Stitch style for the chart',
                    'Cross-stitch charts (.xsd) only. Besides cross-stitch, touching cells of one colour are '
                    'merged into smooth areas and sewn in another style; lines one cell wide are sewn along '
                    'their middle and single cells become round dots. Several hoopings and separate squares '
                    'are for cross-stitch only'),
    'chart_blends': ('Blends in charts', 'Cross-stitch charts (.xsd) only. A blend is two threads in one needle. '
                     'Split: each blended cross is sewn with both threads, one after the other, so both colours show; '
                     'each thread is sewn once with all its crosses. Mixed: one thread of the mixed colour'),
    'chart_erase': ('Parts of the chart not to sew', 'Cross-stitch charts (.xsd) only: set by the chart editor '
                    '(the Edit button under the chart): erased cells and thread colours'),
    'pick_colors': ('Thread colours you picked', 'Colour modes: set with the eyedropper under the picture (“Pick thread '
                    'colours”). Every colour area takes the nearest of these threads; the “Thread colours” number is '
                    'then not used'),
    'cross_as': ('Colours sewn with another thread', 'Machine cross-stitch: set under the result (Thread colours, '
                 '"Sew a colour with another thread"). Items #from=#to:style; style full, light (2 passes) or half'),
    'chart_region': ('Part of the chart to sew', 'Cross-stitch charts (.xsd) only: column, row, width, height in '
                     'chart cells. Set by dragging the hoop frame over the chart; empty = the whole chart'),
    'cross_min_piece': ('Merge pieces smaller than, crosses', 'Tiny pieces take the colour around them, '
                        'so they need no trim. 1: keep everything'),
    # crewel mode (crewel.py)
    'crewel_colors': ('Thread colours', 'Similar shades are merged into this many fill colours'),
    'crewel_pattern': ('Open fillings for plain areas', 'Plain areas are one colour and not part of a shaded shape. '
                       'Auto: large ones take trellis, lattice with knots and brick in turn, '
                       'middle-sized ones seeding (fillings from Jacobean crewel work)'),
    'crewel_outline': ('Sew the outlines in stem stitch', 'Only when the SVG has an "outlines" layer; '
                       'without one the dark lines are sewn as a fill colour'),
    'crewel_flow': ('Stitch direction follows', 'Colour borders: the stitches run along the borders of the colour '
                    'areas. Lines too: also along the lines of the drawing, so they run along the ribs of a pumpkin '
                    'and from end to end of every part between the lines (the Textured fill style)'),
    'crewel_knots': ('French knots in small round areas', 'Off: small round areas get stitches along the form too'),
    'crewel_rows': ('Rows apart, mm', 'Distance between the rows of long-and-short: smaller is denser, more stitches'),
    'crewel_fuzz': ('Feathered edge, mm', 'The rows may end up to this far outside the design, at random, so the edge '
                    'against the fabric looks feathered, like leaves in shop designs. 0: a clean edge'),
    'crewel_stitch': ('Longest stitch, mm', '5.5: long-and-short of 2-5.5 mm; another value: even stitches of that '
                      'length to 1 mm shorter'),
    'crewel_tatami': ('Tatami texture', 'Stitches of one length, the needle points of neighbouring rows a third of '
                      'a stitch apart: an even brick texture'),
    'crewel_leaves': ('Leaves', 'Fishbone: leaves (shapes with a line down the middle) get stitches slanting from '
                      'both edges to the vein, towards the tip'),
    'crewel_shade': ('Shaded tones', 'Every part in this many tones of its colour blended in long-and-short, as in '
                     'Jacobean crewel work: 3 = deep edge, main tone, light heart; leaves deeper on one side of the '
                     'vein. 0: one flat colour per part'),
    'crewel_outer': ('Sew the line round the outside', 'With "Outline in the colour of its area": off leaves out the '
                     'lines round the outside of the design, so its edge is the stitches themselves'),
    # a la Jacobean mode (jacobean.py)
    'jacobean_colors': ('Thread colours', 'Similar shades are merged into this many fill colours'),
    'jacobean_by': ('One filling per', 'Colour: all areas of one thread colour are sewn in the same filling and '
                    'the colours get different ones. Part: every part of the drawing gets its own filling'),
    'jacobean_stitches': ('Fillings to use', 'Comma separated, from: ' + ', '.join(jacobean.STITCHES) + '. '
                          '"all": every one. Each colour (or part) gets one of them, touching ones always '
                          'different. Change "Random pattern variant" for another choice'),
    'jacobean_outline': ('Outlines on top', 'How the outlines layer is sewn over the fillings'),
    # botanical sketch mode (botanical.py)
    'bs_threads': ('Threads', 'Comma separated #rrggbb. The drawing\'s colours are matched to these by colour family; '
                   'the light and dark of the drawing is made by the density of the rows. "auto": picked from '
                   'the drawing (Thread colours)'),
    'bs_tone': ('Tone picture', 'The original PNG the SVG was traced from: light and shadow from it'),
    'bs_light': ('Rows in light parts, mm', ''),
    'bs_mid': ('Rows in half-tones, mm', ''),
    'bs_dark': ('Rows in shadows, mm', 'Light and half-tone rows are every n-th of these, so rows run on through a '
                'change of tone'),
    'bs_cross_angle': ('Cross-hatching angle, \u00b0', 'Deep shadows of wide parts get a second layer of rows at this '
                       'angle to the first'),
    'bs_thin': ('Thin parts, mm', 'Parts narrower than this are one running stitch along their middle'),
    'bs_open': ('Open fabric', 'Share of every form (its lightest side) left as bare fabric; shadows are never opened'),
    'bs_outline': ('Line colour', ''),
    # lace mode (lace.py)
    'lace_spacing': ('Net spacing, mm', 'Distance between the lines of the diamond net'),
    'lace_angle': ('Net angle, °', 'The net lines run at plus and minus this angle from horizontal. '
                   '45: square diamonds, 60: tall diamonds'),
    'lace_border': ('Border', 'How the outlines are sewn on top of the net'),
    'lace_ties': ('Tie the net', 'Every other crossing of the net gets a small bar across it'),
    'pearl_pattern': ('Pearl pattern', 'Big and small pearls in turn, or all the same size'),
    'lace_border_width': ('Satin border width, mm', ''),
    'pearl_rows': ('Pearl rows', 'Rows of small star-stitch pearls along the outer edge of the design. '
                   'The inner row is sewn in the outline colour'),
    'pearl_size': ('Pearl size, mm', 'Diameter of one pearl'),
    'pearl_gap': ('Gap between pearls, mm', ''),
    'pearl_color': ('Outer pearl colour', 'As #rrggbb'),
    'random_satin': ('Random satin', 'Makes every satin look organic, like hand embroidery or fur: ragged '
                     'edges, uneven spacing, long stitches split at random places. Affects satin lines, satin '
                     'fills, satin areas, charts in satin style, the lace satin border and the colour hand-style fill '
                     '(its stitches reach unevenly over the borders between colours); underlay, base and the '
                     'appliqu\u00e9 cover stay even. Off: smooth machine satin'),
    'random_satin_seed': ('Random satin variant', 'Another number gives another pattern of irregularities'),
    'seed': ('Random pattern variant', 'A different number gives a different pattern of irregularities'),
}

def options_payload():
    """what the page needs to build its form: the options and the ready-made styles"""
    return {'options': option_schema(), 'styles': presets.web_list(), 'style_keep': sorted(presets.KEEP),
            'style_default': presets.DEFAULT}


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
    """modes in which the form shows an option (None = all)"""
    if dest in ('hoopings', 'hoop_margin', 'tiles', 'tile_seam'):
        return [m for m in svg2pes.build_parser()._option_string_actions['--mode'].choices
                if m not in ('lace', 'jacobean', 'botanical')]
    if dest in patch.OPTION_DESTS:
        return None                                      # every style can be a patch
    if dest in botanical.OPTION_DESTS:
        return ['botanical']
    if dest in ('colors', 'seed', 'fills_layer'):
        extra_b = ['botanical']
    else:
        extra_b = []
    if dest in SHARED:
        return None
    if dest == 'white_inside':
        return ['handfill', 'both', 'cross', 'cross-outline', 'lace']
    if dest == 'max_trims':
        return ['handfill', 'both', 'crewel', 'lace', 'cross-outline', 'botanical']
    if dest == 'hoop_overlap':
        return ['outlines', 'handfill', 'both', 'crewel', 'cross-outline']
    if dest in crewel.OPTION_DESTS:
        return ['crewel']
    if dest in jacobean.OPTION_DESTS:
        return ['jacobean']
    if dest in lace.OPTION_DESTS:
        return ['lace']
    extra = ((['crewel'] if dest in crewel.SHARED_DESTS else []) + (['jacobean'] if dest in jacobean.SHARED_DESTS else [])
             + (['lace'] if dest in lace.SHARED_DESTS else []))
    if dest == 'outline_color':
        return ['both', 'cross-outline', 'cross-lines', 'botanical'] + extra
    if dest == 'outline_match':
        return ['both', 'cross-outline', 'crewel']
    if dest == 'under_lines':
        return ['handfill']                             # 'both' sews the outlines on top anyway
    if dest == 'chart_style':
        return ['cross']                                # the page shows it only for charts
    if dest in crossstitch.OPTION_DESTS:
        if dest == 'cross_small_line':
            return ['cross-outline']
        if dest in ('cross_cover', 'cross_min_piece', 'cross_background'):
            return ['cross', 'cross-outline']           # colour areas only
        return ['cross', 'cross-outline', 'cross-lines']
    if dest in handfill.OPTION_DESTS:
        return ['handfill', 'both'] + (['cross', 'cross-outline'] if dest in crossstitch.SHARED_DESTS else []) + extra \
            + extra_b
    if dest in ('layer', 'outline_source', 'blob_width', 'speck'):
        extra = extra + ['cross-lines']
    if dest in ('layer', 'stitch', 'min_stitch', 'min_drop', 'simplify', 'tol', 'bridge', 'min_piece'):
        extra = extra + ['botanical']
    return ['outlines', 'both', 'cross-outline'] + extra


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
    # advanced: the mode first (styles set it; changing it by hand makes a style of one's own)
    out.sort(key=lambda o: (not o['primary'],
                            PRIMARY.index(o['name']) if o['primary'] else o['name'] != 'mode'))
    return out


# text options that may be long: the chart editor writes one rectangle per erased run of cells
TEXT_LIMITS = {'chart_erase': 400_000, 'pick_colors': 2000}


def signed_option(name):
    """number options that may be negative: the angles (-45 = slanting like /)"""
    return name.endswith('angle')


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
                if not np.isfinite(v) or (v < 0 and not signed_option(k)):
                    raise ValueError
            elif o['kind'] == 'choice':
                # the form sends select values as strings; match int choices too
                c = [c for c in o['choices'] if str(c) == str(v)]
                if not c:
                    raise ValueError
                v = c[0]
            else:
                v = str(v)[:TEXT_LIMITS.get(k, 200)]
        except (TypeError, ValueError):
            raise UserError(400, f'Invalid value for "{o["label"]}": {v!r}')
        opts[k] = v
    if raw.get('name'):
        import re
        opts['name'] = re.sub(r'[^\w.-]+', '_', str(raw['name']))[:60] or 'design'   # file names in the ZIP
    if 'hoop' in raw and raw['hoop']:
        opts['hoop'] = str(raw['hoop'])[:20]          # 'WxH' mm from the page's hoop picker
    if opts.get('mode') == 'lace':                    # lace is always one hooping: a leftover tick is ignored
        opts['hoopings'] = opts['tiles'] = False
    if opts.get('patch') and (opts.get('hoopings') or opts.get('tiles')):
        raise UserError(400, 'A patch is sewn in one hooping: untick "Bigger than the hoop" or "Make it a patch"')
    smax = LIMITS['size_mm_hoopings'] if opts.get('hoopings') or opts.get('tiles') else LIMITS['size_mm']
    if 'size' in opts and not 5 <= opts['size'] <= smax:
        raise UserError(400, f'Size must be between 5 and {smax:g} mm')
    if 'ppmm' in opts and not 5 <= opts['ppmm'] <= LIMITS['ppmm']:
        raise UserError(400, f'Resolution must be between 5 and {LIMITS["ppmm"]:g} px/mm')
    if 'stitch' in opts and opts['stitch'] < 0.5:
        raise UserError(400, 'Stitch cannot be shorter than 0.5 mm')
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
        if common.local_tag(el.tag) != 'g' or not el.get('id'):
            continue
        item = dict(id=el.get('id'), label=el.get(ink + 'label') or el.get('id'))
        (layers if el.get(ink + 'groupmode') == 'layer' else groups).append(item)
    return layers or groups[:50]


def _aspect(path, *layers):
    polys = []
    for layer in layers:
        polys += list(raster.outline_polygons(path, layer, tol=5.0)[0])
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
            msg = f'Layer "{msg.split(chr(34))[1]}" not found or empty. Choose another layer.'
        raise UserError(422, msg or 'Could not read the SVG')
    except ET.ParseError as e:
        raise UserError(422, f'The SVG is damaged: {e}')
    except UserError:
        raise
    except MemoryError:
        raise UserError(422, 'Size or resolution is too large')
    except Exception as e:  # noqa: BLE001 - show the reason to the user
        raise UserError(422, f'Conversion error: {type(e).__name__}: {e}')


def _chart_info(path):
    """inspect() for a cross-stitch chart: size, colours and a picture of the chart"""
    import xsdpattern
    from PIL import Image
    with open(path, 'rb') as f:
        try:
            ch = xsdpattern.read_xsd(f.read())
        except xsdpattern.XsdError as e:
            raise UserError(422, str(e))
    cells = ch['cells']
    rows = np.flatnonzero((cells >= 0).any(1))
    cols = np.flatnonzero((cells >= 0).any(0))
    x0 = y0 = 0
    if len(rows):
        x0, y0 = int(cols[0]), int(rows[0])
        cells = cells[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    h, w = cells.shape
    pal = np.array([p['rgb'] for p in ch['palette']] + [(255, 255, 255)], np.uint8)
    k = max(1, min(8, 400 // max(w, h)))
    img = Image.fromarray(pal[cells]).resize((w * k, h * k), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    used_set = (set(cells[cells >= 0].ravel().tolist()) | {l[-1] for l in ch['lines']}
                | {k[-1] for k in ch['knots']})
    used = len(chart.chart_threads(ch['palette'], used_set)[0])     # real threads, each once
    nbl = sum(1 for i in used_set if len(ch['palette'][i].get('blend') or []) > 1)
    note = (f'Cross-stitch chart: {w} × {h} crosses, {used} threads'
            + (f', {nbl} of them blends (two threads in one needle)' if nbl else '')
            + (f', {len(ch["lines"])} back stitches' if ch['lines'] else '')
            + (f', {len(ch["knots"])} french knots' if ch['knots'] else '')
            + '. It is sewn as machine cross-stitch, one cross per chart cell, or in another '
              '"Stitch style for the chart".')
    return {'layers': [], 'layer': 'outlines', 'fills_layer': 'fills', 'aspect': w / h, 'chart': True,
            'chart_box': [x0, y0, int(w), int(h)], 'chart_size': [int(ch['width']), int(ch['height'])],
            'chart_colors': used, 'notes': [note], 'thumb': 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode(),
            'chart_edit': _chart_edit_data(ch)}


def _chart_edit_data(ch):
    """the whole chart for the page's chart editor: cells (palette index + 1 per cell, 0 =
    empty, little-endian uint16, base64), palette, back stitches and knots in chart cells"""
    cells = (ch['cells'].astype(np.int32) + 1).astype('<u2')
    pal = []
    for p in ch['palette']:
        name = ('blend ' + ' + '.join(b['number'] for b in p['blend'])) if p.get('blend') \
            else (p['number'] + ' ' + p['name']).strip()
        pal.append({'hex': p['hex'], 'name': name})
    r = lambda v: round(float(v), 3)
    return {'w': int(ch['width']), 'h': int(ch['height']),
            'cells': base64.b64encode(cells.tobytes()).decode(), 'palette': pal,
            'lines': [[r(a), r(b), r(c), r(d), int(p)] for a, b, c, d, p in ch['lines']],
            'knots': [[r(a), r(b), int(p)] for a, b, p in ch['knots']]}


def inspect(path, layer='', fills_layer='', mode='outlines'):
    """layers of the SVG, the layers to preselect and the design aspect ratio.
    Missing "outlines" / "fills" layers are offered as automatic ones: the
    converter makes them (see layers.py)"""
    if chart.is_chart(path):
        return run(_chart_info, path)
    layers = run(_layers, path)
    for name in ('fills', 'outlines'):
        if not run(layerfix.has_layer, path, name):
            layers = [l for l in layers if l['id'] != name] + [dict(id=name, label=f'{name} (auto)', auto=True)]
    ids = [l['id'] for l in layers]
    defaults = svg2pes.default_options()

    def pick(want, default):
        return want if want in ids else (default if default in ids else (ids[0] if ids else default))
    chosen = pick(layer, defaults.get('layer', 'outlines'))
    chosen_fills = pick(fills_layer, defaults.get('fills_layer', 'fills'))
    if strokes.is_lines(path):
        w, h = np.ptp(np.vstack([p for _, p in run(strokes.read, path)] or [np.zeros((1, 2))]), axis=0)
        return {'layers': layers, 'layer': chosen, 'fills_layer': chosen_fills, 'aspect': float(w / h) if h > 0 else 1.0,
                'notes': ['this drawing is made of stitch lines: they are sewn as drawn, the style is not used']}
    aspect, notes = None, []
    lays = layerfix.needed_layers(mode, chosen, chosen_fills)
    try:
        src, notes, tmp = run(layerfix.prepare, path, lays)
        try:
            aspect = run(_aspect, src, *lays)
        finally:
            if tmp:
                os.remove(tmp)
    except UserError as e:
        notes = [e.message]
    return {'layers': layers, 'layer': chosen, 'fills_layer': chosen_fills, 'aspect': aspect,
            'notes': notes}


def group_parts(path):
    """the SVG regrouped by parts of the drawing (petals, leaves...) instead of by colour
    (parts.py): {svg (text), parts (count), notes}"""
    if chart.is_chart(path):
        raise UserError(422, 'Only SVG drawings can be grouped into parts')
    out = path + '.parts.svg'
    try:
        notes = run(parts.regroup, path, out)
        with open(out, encoding='utf-8') as f:
            text = f.read()
    finally:
        if os.path.exists(out):
            os.remove(out)
    n = len(re.findall(r'<g id="part-\d+"', text))
    if n == 0:
        raise UserError(422, 'No parts found in this drawing')
    return {'svg': text, 'parts': n, 'notes': notes}


def make_text(req, font_data=None):
    """text written in a font, as an SVG drawing to embroider (lettering.py).
    req {text, font (id of lettering.FONTS), weight, align, line_gap, letter_space, colour};
    font_data: the bytes of the user's own font file, used instead of req font.
    Returns {svg (text), notes}"""
    def num(k, lo, hi, default):
        v = req.get(k)
        if v in (None, ''):
            return default
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise UserError(422, f'{k} must be a number')
        if not lo <= v <= hi:
            raise UserError(422, f'{k} must be between {lo:g} and {hi:g}')
        return v
    text = req.get('text')
    if not isinstance(text, str):
        raise UserError(422, 'Write some text first')
    if font_data is not None and len(font_data) > 30 * 1024 * 1024:
        raise UserError(422, 'The font file is larger than 30 MB')
    font = font_data if font_data else str(req.get('font') or lettering.DEFAULT_FONT)
    if not font_data and font not in lettering.FONTS:
        raise UserError(422, f'Unknown font "{font}"')
    try:
        svg, notes = lettering.text_svg(text, font=font, weight=num('weight', 1, 1000, None),
                                        align=str(req.get('align') or 'center'),
                                        line_gap=num('line_gap', 0.3, 4, 1.0),
                                        letter_space=num('letter_space', -50, 200, 0.0),
                                        colour=str(req.get('colour') or '#000000'))
    except lettering.LetteringError as e:
        raise UserError(422, str(e))
    except Exception as e:  # noqa: BLE001 - a broken font file
        raise UserError(422, f'Could not write the text with this font: {type(e).__name__}: {e}')
    return {'svg': svg, 'notes': notes}


def clean_svg(path, req):
    """the SVG tidied for embroidery (cleanup.py): req {size (mm), threads, min_area, min_width};
    returns {svg (text), notes}"""
    if chart.is_chart(path):
        raise UserError(422, 'Only SVG drawings can be cleaned up')
    try:
        size = float(req.get('size') or cleanup.SIZE_MM)
        min_area = float(req.get('min_area') or cleanup.MIN_AREA)
        min_width = float(req.get('min_width') or cleanup.MIN_WIDTH)
    except (TypeError, ValueError):
        raise UserError(422, 'size, min_area and min_width must be numbers')
    if not (5 <= size <= LIMITS.get('size_mm', 300) and 0 < min_area <= 50 and 0 < min_width <= 10):
        raise UserError(422, 'size, min_area or min_width out of range')
    brand = req.get('threads') or 'madeira-polyneon'
    if brand not in threadlib.CHOICES:
        raise UserError(422, f'unknown thread brand {brand}')
    out = path + '.clean.svg'
    try:
        notes = run(cleanup.cleanup, path, out, size, min_area, min_width, brand)
        with open(out, encoding='utf-8') as f:
            text = f.read()
    finally:
        if os.path.exists(out):
            os.remove(out)
    return {'svg': text, 'notes': notes}


def convert_hoopings(path, opts):
    """a design bigger than the hoop: one PES per hooping, the plan, all of it in a ZIP"""
    if chart.is_chart(path) and opts.get('chart_style', 'cross') != 'cross':
        raise UserError(422, 'A chart in several hoopings or separate squares is sewn as cross-stitch only. '
                             'Choose cross-stitch as the stitch style, or sew a part of the chart')
    base = opts.pop('name', None) or 'design'
    mod = tiles if opts.get('tiles') else hooping
    if opts.get('tiles'):
        opts['hoopings'] = False
    import handfill
    handfill.configure_from(opts)        # the thread colours picked with the eyedropper
    out = run(mod.convert, path, base, **opts)   # positional: opts may hold 'base' (--base)
    res = out['result']
    kinds = ['stitch', 'jump', 'start']
    xs, ys, ks, cs, palette, pal_idx = [], [], [], [], [], {}
    info = res['info']
    shift = {}            # separate squares: the preview shows them apart, as they are cut out
    if info.get('tiles'):
        s_, gap = info['seam'], 2 * info['seam'] + 3
        shift = {p['number']: (s_ + p['bx'] * gap, s_ + p['by'] * gap) for p in res['parts']}
    for num, pts in hooping.global_stitches(res):
        first = True
        dx, dy = shift.get(num, (0.0, 0.0))
        for x, y, kind, rgb, ti in pts:
            x, y = x + dx, y + dy
            h = '#%02x%02x%02x' % rgb
            if h not in pal_idx:
                pal_idx[h] = len(palette); palette.append(h)
            xs.append(round(float(x), 2)); ys.append(round(float(y), 2))
            ks.append(2 if first else kinds.index(kind)); cs.append(pal_idx[h])
            first = False
    parts = []
    for p, name in zip(res['parts'], mod.part_names(base, res['parts'])):
        parts.append(dict(number=p['number'], file=name, pes=base64.b64encode(p['pes']).decode(),
                          centre=[round(float(v) + d, 1) for v, d in zip(p['centre'], shift.get(p['number'], (0, 0)))],
                          fits=p['fits'], label=p.get('label'), empty=p.get('empty', False),
                          checks=len(p['checks']), marks=len(p['marks_in']), design_trims=p['design_trims'],
                          **_jsonable(p['info'])))
    W, H = info['field']
    return {
        'hoopings': {'parts': parts, 'field': [W, H], 'size_mm': _jsonable(info['size_mm']),
                     'grid': [info['nbx'], info['nby']], 'cross_mm': info.get('cell'),
                     'tiles': bool(info.get('tiles')), 'side': info.get('side'), 'seam': info.get('seam'),
                     'plan': 'data:image/png;base64,' + base64.b64encode(out['png']).decode(),
                     'zip': base64.b64encode(out['zip']).decode(), 'lines': out['lines']},
        'stats': {'layer_notes': info.get('layer_notes', [])},
        'options': opts,
        'path': {'x': xs, 'y': ys, 'k': ks, 'kinds': kinds, 'c': cs, 'palette': palette},
        'canvas_mm': _canvas(info),
        'mask': None,
    }


def _canvas(info):
    w, h = float(info['size_mm'][0]), float(info['size_mm'][1])
    if info.get('tiles'):
        s_, gap = info['seam'], 2 * info['seam'] + 3
        w += 2 * s_ + (info['nbx'] - 1) * gap
        h += 2 * s_ + (info['nby'] - 1) * gap
    return [w, h]


def convert(path, opts):
    """run the converter with cleaned options; JSON-ready result for the page"""
    if opts.get('tiles'):
        return convert_hoopings(path, opts)
    if opts.get('hoopings'):
        return convert_hoopings(path, opts)
    opts = {k: v for k, v in opts.items() if k != 'name'}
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
        # with a thread brand the preview shows the brand's colours
        swap = {t['design'].lower(): t['hex'] for t in res['stats'].get('threads') or [] if t['brand']}
        path_json['palette'] = [swap.get(h.lower(), h) for h in res['palette']]
    thread_svg = None
    if not chart.is_chart(path) and not strokes.is_lines(path):
        # the drawing with its colours merged into the threads: the page shows it to choose
        # stitch styles by block (areas.thread_svg)
        try:
            import areas
            o = svg2pes.default_options(); o.update(opts)
            thread_svg = areas.thread_svg(path, o)
        except (SystemExit, Exception):  # noqa: BLE001 - then no stitch styles for this design
            thread_svg = None
    frame = None
    fr = res['stats'].get('frame')
    if fr is not None and res['stitch_pts']:
        # preview mm -> SVG units, to find the shape under a tap on the preview:
        # svg = (mm - c) / scale + (xc, yc)
        import areas
        c = areas._centre(res)
        frame = {'xc': float(fr[0]), 'yc': float(fr[1]), 'scale': float(fr[2]), 'cx': float(c[0]), 'cy': float(c[1])}
    return {
        'pes': base64.b64encode(res['pes']).decode(),
        'stats': _jsonable(res['stats']),
        'options': opts,
        'thread_svg': thread_svg,
        'frame': frame,
        'path': path_json,
        'canvas_mm': [w / ppmm, h / ppmm],
        'mask': _rgb_png(res['rgb'], ppmm) if 'rgb' in res else _mask_png(res['mask'], ppmm),
    }


def is_pes(data):
    """a Brother PES embroidery file starts with "#PES" and a version"""
    return data[:4] == b'#PES'


def _view_pes(path):
    import pyembroidery as pe
    with open(path, 'rb') as f:
        data = f.read()
    if not is_pes(data):
        raise UserError(422, 'This does not look like a PES embroidery file')
    pat = pe.read_pes(io.BytesIO(data))
    if pat is None or not any((c & pe.COMMAND_MASK) == pe.STITCH for _, _, c in pat.stitches):
        raise UserError(422, 'The PES file has no stitches, or it is damaged')
    x0, y0, x1, y1 = pat.bounds()
    # path for the preview: mm from the design's top-left corner, a thread colour per point
    kinds = ['run', 'jump', 'trim', 'start']
    xs, ys, ks, cs = [], [], [], []
    col, prev, trim_next, cut = 0, None, False, False
    seg = []                                       # stitch lengths, mm
    per_col = {}                                   # thread colour -> [stitches, length mm]
    trims = jumps = loose = changes = stops = 0
    in_jump = False
    for x, y, c in pat.stitches:
        cmd = c & pe.COMMAND_MASK
        if cmd == pe.COLOR_CHANGE:
            col += 1; changes += 1; prev = None; cut = True   # the machine cuts at a colour change
            continue
        if cmd == pe.TRIM:
            trims += 1; trim_next = cut = True; prev = None
            continue
        if cmd == pe.STOP:
            stops += 1
            continue
        if cmd == pe.END:
            break
        if cmd not in (pe.STITCH, pe.JUMP):
            continue
        if cmd == pe.JUMP:
            if not xs:                             # the move to the first stitch is not a jump
                continue
            if not in_jump:
                jumps += 1
                if not cut:
                    loose += 1                     # thread left lying across: cut it by hand
            in_jump = True; prev = None
            k = 1
        else:
            in_jump = cut = False
            if prev is not None:
                d = ((x - prev[0]) ** 2 + (y - prev[1]) ** 2) ** 0.5 / 10
                if d > 0.05:
                    seg.append(d)
                pc = per_col.setdefault(col, [0, 0.0]); pc[1] += d
            per_col.setdefault(col, [0, 0.0])[0] += 1
            prev = (x, y)
            k = 3 if not xs else 0
        if trim_next and xs:                       # trim mark at the needle position before moving on
            xs.append(xs[-1]); ys.append(ys[-1]); ks.append(2); cs.append(cs[-1])
            trim_next = False
        xs.append(round((x - x0) / 10, 2)); ys.append(round((y - y0) / 10, 2)); ks.append(k); cs.append(col)
    ncol = max(len(pat.threadlist), col + 1)
    threads, palette = [], []
    for i in range(ncol):
        t = pat.threadlist[i] if i < len(pat.threadlist) else pe.EmbThread('#000000')
        hexc = t.hex_color()
        palette.append(hexc)
        st, ln = per_col.get(i, [0, 0.0])
        threads.append(dict(n=i + 1, hex=hexc, name=t.description or '', number=t.catalog_number or '',
                            brand=t.brand or t.chart or '', stitches=st, length_m=round(ln / 1000, 2)))
    seg = np.array(seg) if seg else np.array([0.0])
    hmax, h6 = pesio.needle_hits(pat)
    stitches = sum(t['stitches'] for t in threads)
    stats = dict(stitches=stitches, colors=ncol, color_changes=changes, trims=trims, jumps=jumps, loose_jumps=loose, stops=stops,
                 bbox_mm=((x1 - x0) / 10, (y1 - y0) / 10), min_len=float(seg.min()), max_len=float(seg.max()),
                 median_len=float(np.median(seg)), short_lt_1mm=int((seg < 1.0).sum()),
                 long_gt_7mm=int((seg > 7.0).sum()), total_m=round(float(seg.sum()) / 1000, 2),
                 needle_hits_max=hmax, spots_hit_6plus=h6, threads=threads,
                 name=str(pat.extras.get('Name') or ''), version=pat.extras.get('version'))
    return {
        'viewed': True,
        'pes': base64.b64encode(data).decode(),     # for "Download" in another format
        'stats': _jsonable(stats),
        'path': {'x': xs, 'y': ys, 'k': ks, 'kinds': kinds, 'c': cs, 'palette': palette},
        'canvas_mm': [max(1.0, (x1 - x0) / 10), max(1.0, (y1 - y0) / 10)],
        'mask': None,
    }


def view_pes(path):
    """read a PES embroidery file for the viewer: stitch path, threads and statistics"""
    return run(_view_pes, path)

def recolour(req):
    """change thread colours of a finished design without converting it again:
    req {pes (base64), colours {thread index: '#rrggbb'}, threads (brand)}.
    Returns {pes (base64), threads (stats thread list, as the PES now has them)}"""
    brand = str(req.get('threads') or 'design')
    if brand != 'design':
        import threads as thr
        if brand not in thr.BRANDS:
            raise UserError(400, f'Unknown thread brand {brand}')
    try:
        data, th = pesio.recolour(base64.b64decode(req['pes']), dict(req.get('colours') or {}), brand)
    except (KeyError, TypeError, ValueError) as e:
        raise UserError(400, f'Could not change the colours: {e}')
    return {'pes': base64.b64encode(data).decode(), 'threads': _jsonable(th)}


def reorder(req):
    """sew the thread colours of a finished design in another order (sewingorder.py):
    req {pes (base64), order [thread indices of this PES, first sewn first], base [place of
    each thread of this PES in the order of the conversion], threads (brand)}.
    Returns {pes (base64), threads (stats thread list), report {exposed_mm, buried_mm,
    exposed {new index: mm}, buried {..}, trims_before, trims, base (for the new PES)}}"""
    import sewingorder
    brand = str(req.get('threads') or 'design')
    if brand != 'design':
        import threads as thr
        if brand not in thr.BRANDS:
            raise UserError(400, f'Unknown thread brand {brand}')
    try:
        data, th, rep = sewingorder.reorder(base64.b64decode(req['pes']), list(req['order']),
                                            req.get('base'), brand)
    except (KeyError, TypeError, ValueError) as e:
        raise UserError(400, f'Could not change the sewing order: {e}')
    return {'pes': base64.b64encode(data).decode(), 'threads': _jsonable(th), 'report': _jsonable(rep)}


def export(req):
    """the downloaded file in another format (pesio.FORMATS), made from the PES the
    page already has, so changing the format needs no new conversion.
    req: {format, pes (base64)} for one design, or {format, base, hoopings: {parts:
    [{number, pes}], plan (data URL), lines}} for all hoopings (a ZIP).
    Returns {name: suffix with extension, data: base64}"""
    import zipfile
    fmt = str(req.get('format') or 'pes').lower()
    if fmt not in pesio.FORMATS:
        raise UserError(400, f'Unknown format {fmt}')
    try:
        if 'hoopings' in req:
            hp = req['hoopings']
            base = re.sub(r'[^\w.-]+', '_', str(req.get('base') or 'design'))[:60] or 'design'
            lines = [str(ln) for ln in hp['lines']]
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
                for p in hp['parts']:
                    pes_name = os.path.basename(str(p.get('file') or f'{base}_part{int(p["number"])}.pes'))
                    name = os.path.splitext(pes_name)[0] + '.' + fmt
                    z.writestr(name, pesio.export(base64.b64decode(p['pes']), fmt))
                    lines = [ln.replace(pes_name, name) for ln in lines]   # the guide names the part files
                kind = 'tiles' if hp.get('tiles') else 'hoopings'
                z.writestr(f'{base}_{kind}.png', base64.b64decode(hp['plan'].split(',', 1)[-1]))
                z.writestr(f'{base}_{kind}.txt', '\r\n'.join(lines) + '\r\n')
            return {'name': f'_{kind}.zip', 'data': base64.b64encode(buf.getvalue()).decode()}
        data = pesio.export(base64.b64decode(req['pes']), fmt)
    except (KeyError, TypeError, ValueError) as e:
        raise UserError(400, f'Could not make the {fmt.upper()} file: {e}')
    return {'name': '.' + fmt, 'data': base64.b64encode(data).decode()}


def cf_pack(path, req):
    """a Creative Fabrica listing pack (cfpack.py): the design fitted to every chosen hoop, in every
    chosen format, with preview images, the sewing information PDF and the listing text, in a ZIP.
    req: {options (as for convert), hoops [..], formats [..], title, style (style id), name}.
    Returns {name: ZIP file name, data: base64, sizes: [...], listing: text}"""
    if chart.is_chart(path):
        raise UserError(422, 'The Creative Fabrica pack is made from SVG drawings; a cross-stitch chart keeps its own size')
    opts = clean_options(dict(req.get('options') or {}))
    opts.pop('name', None)
    if opts.get('hoopings') or opts.get('tiles'):
        raise UserError(422, 'A Creative Fabrica pack is made of designs that fit one hoop: '
                             'switch off "several hoopings" and "separate squares" first')
    hoops = [str(h) for h in (req.get('hoops') or [])][:8]
    formats = [str(f).lower() for f in (req.get('formats') or [])][:len(pesio.FORMATS)]
    for h in hoops:
        try:
            w, hh = hooping.parse_hoop(h)
        except SystemExit as e:
            raise UserError(400, str(e))
        if max(w, hh) > LIMITS['size_mm']:
            raise UserError(400, f'The hoop {h} is bigger than this site makes ({LIMITS["size_mm"]:.0f} mm)')
    style = next((s['name'] for s in presets.STYLES if s['id'] == req.get('style')), None)
    name = re.sub(r'[^\w.-]+', '_', str(req.get('name') or 'design'))[:60] or 'design'
    try:
        res = run(cfpack.build, path, opts, hoops=hoops, formats=formats, name=name,
                  title=str(req.get('title') or '')[:120], style_name=style)
    except ValueError as e:
        raise UserError(422, str(e))
    return {'name': res['name'] + '.zip', 'data': base64.b64encode(res['zip']).decode(),
            'sizes': res['sizes'], 'listing': res['listing'], 'title': res['title']}
