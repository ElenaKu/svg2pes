"""
randsatin.py - random satin for svg2pes.py (option --random-satin).

A machine satin is perfectly even: every stitch the same width, the same
distance from the next one, one long float from edge to edge. Random satin
breaks that evenness on purpose so the satin looks organic, closer to hand
embroidery or to fur and feathers:

  width     each stitch end lands a random distance outside (wider) or inside
            (narrower) the edge, so the edges of the satin are ragged
  spacing   the distance between neighbouring stitches varies at random
  splits    stitches longer than a set length are split into shorter ones,
            with the split points at random places, so wide satin gets a
            soft brushed texture instead of a row of long shiny floats;
            this also lets wider areas stay satin (light: up to 12 mm;
            medium and strong: any width, a wide area becomes a soft
            split satin like fur instead of tatami)

The idea follows the random satin parameters of Ink/Stitch (random width
increase / decrease, random zig-zag spacing, random-phase split stitches);
this is an independent implementation.

It changes every satin of a design: satin line styles (satin, satin-var,
filigree), satin fills (--fill auto / satin), satin areas (--area-style),
.xsd charts in --chart-style satin, the satin border of lace and the
hand-style colour fill (--mode handfill / both: row ends reach a random way
over the borders between colours, rows unevenly spaced). Underlay, the base
and the cover satin of applique stay even (the cover must hide the raw
fabric edge). The randomness is repeatable: the same --random-satin-seed
gives the same stitches; another number gives another variant.
"""
import math
import numpy as np

# inc / dec: largest outward / inward shift of a stitch end, as a share of half the
#            satin width (capped at MAX_SHIFT mm)
# spacing:   largest change of the distance to the next stitch, share of the spacing
# split:     stitches longer than this (mm) are split; jitter: how far split points wander
# satin_max: split stitches leave no long loose floats, so areas up to this wide (mm)
#            stay satin (if --satin-max is smaller) instead of turning into tatami
LEVELS = {
    'off': None,
    'light': dict(inc=0.20, dec=0.10, spacing=0.10, split=4.0, jitter=0.3, satin_max=12.0),
    'medium': dict(inc=0.45, dec=0.20, spacing=0.20, split=3.5, jitter=0.5, satin_max=1000.0),
    'strong': dict(inc=0.90, dec=0.25, spacing=0.30, split=3.0, jitter=0.6, satin_max=1000.0),
}
MAX_SHIFT = 2.5      # mm: no stitch end moves further than this from the edge
MIN_PIECE = 1.0      # mm: a split never leaves a stitch shorter than this


class _State:
    params = None
    rng = None


def add_arguments(ap):
    ap.add_argument('--random-satin', choices=list(LEVELS), default='off',
                    help='random satin: ragged edges, uneven spacing and split long stitches, so every satin '
                         '(lines, fills, areas, chart satin, lace border) looks organic, like hand embroidery or fur. '
                         'light, medium, strong = how irregular. Default off')
    ap.add_argument('--random-satin-seed', type=int, default=1,
                    help='variant of the random satin: another number gives another pattern of irregularities')


def configure(level='off', seed=1):
    """switch random satin on (light / medium / strong) or off for the next conversion"""
    _State.params = LEVELS.get(level or 'off')
    _State.rng = np.random.default_rng(int(seed or 0)) if _State.params else None


def configure_from(opts):
    """configure from an options dict or argparse namespace"""
    get = opts.get if isinstance(opts, dict) else (lambda k, d=None: getattr(opts, k, d))
    configure(get('random_satin', 'off'), get('random_satin_seed', 1))


def active():
    return _State.params is not None


def params():
    return _State.params


def satin_max(limit):
    """widest satin (mm) when random satin is on: split stitches allow wider satin"""
    p = _State.params
    return max(limit, p['satin_max']) if p else limit


def width_shift(half_width):
    """random shift (mm, + = outward) of one stitch end of a satin `half_width` wide"""
    p = _State.params
    f = _State.rng.uniform(-p['dec'], p['inc'])
    return float(np.clip(f * half_width, -MAX_SHIFT, MAX_SHIFT))


def width_factors(half_widths):
    """per stitch end: multiply the half width by this"""
    hw = np.maximum(np.asarray(half_widths, float), 1e-6)
    return np.array([1.0 + width_shift(h) / h for h in hw])


def spacing_shift(spacing, n):
    """n random shifts (mm) along the satin for stitches `spacing` apart"""
    a = _State.params['spacing'] * spacing / 2.0
    return _State.rng.uniform(-a, a, n)


def split(points, start=None):
    """split stitches longer than the level's split length; points: (N,2) needle points.
    `start`: the needle position before points[0] (its stitch is split too).
    Split points sit at random places along each stitch (random phase), so the
    splits of neighbouring stitches do not line up."""
    p = _State.params
    pts = np.asarray(points, float).reshape(-1, 2)
    if p is None or len(pts) == 0:
        return pts
    out = []
    prev = None if start is None else np.asarray(start, float)
    for q in pts:
        if prev is not None:
            d = math.hypot(*(q - prev))
            if d > p['split'] and d >= 2 * MIN_PIECE:
                n = max(2, math.ceil(d / p['split']))
                n = min(n, int(d // MIN_PIECE))
                ts = (np.arange(1, n) + _State.rng.uniform(-0.5, 0.5, n - 1) * p['jitter']) / n
                ts = np.clip(ts, MIN_PIECE / d, 1 - MIN_PIECE / d)
                ts = np.sort(ts)
                keep = [t for i, t in enumerate(ts) if i == 0 or (t - ts[i - 1]) * d >= MIN_PIECE]
                for t in keep:
                    out.append(prev + (q - prev) * t)
        out.append(q)
        prev = q
    return np.array(out)
