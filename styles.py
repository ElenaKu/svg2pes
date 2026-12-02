"""
styles.py - decorative line styles for svg2pes.py (option --line).

Every style turns one line piece (a polyline of running-stitch needle points,
in mm) into needle points that start at the first point and end exactly at
the last one, so the jump-free route is unchanged.

  run      plain running stitch (default)
  triple   bean / triple stitch: every stitch is sewn forward, back, forward
  satin    narrow satin column of fixed width (--line-width)
  satin-var satin whose width follows the thickness of the original line
           (scaled so the median line gets --line-width), tapered at free ends
  zigzag   open zig-zag (--line-width wide, --deco-step apart)
  feather  feather / herringbone: short branches alternating left and right
  blanket  blanket stitch: spikes to one side at every step
  wave     running stitch along a sine wave around the line
"""
import math
import numpy as np

LINE_STYLES = ('run', 'triple', 'satin', 'satin-var', 'zigzag', 'feather', 'blanket', 'wave')


def _resample(p, step):
    p = np.asarray(p, float)
    seg = np.hypot(*np.diff(p, axis=0).T)
    cl = np.concatenate([[0], np.cumsum(seg)])
    L = cl[-1]
    if L < 1e-9:
        return p[:1], np.zeros(1), 0.0
    n = max(1, int(round(L / step)))
    s = np.linspace(0, L, n + 1)
    q = np.column_stack([np.interp(s, cl, p[:, 0]), np.interp(s, cl, p[:, 1])])
    return q, s, L


def _normals(q, smooth_pts=3):
    if len(q) < 2:
        return np.zeros_like(q)
    t = np.gradient(q, axis=0)
    if smooth_pts > 1 and len(q) > 2 * smooth_pts:
        k = np.ones(smooth_pts) / smooth_pts
        t = np.column_stack([np.convolve(np.pad(t[:, i], smooth_pts, mode='edge'), k, 'same')[smooth_pts:-smooth_pts]
                             for i in range(2)])
    n = np.column_stack([-t[:, 1], t[:, 0]])
    ln = np.hypot(*n.T)[:, None]
    ln[ln < 1e-9] = 1
    return n / ln


def _taper(s, L, free0, free1, length=1.5, floor=0.35):
    f = np.ones_like(s)
    if free0:
        f = np.minimum(f, floor + (1 - floor) * np.clip(s / length, 0, 1))
    if free1:
        f = np.minimum(f, floor + (1 - floor) * np.clip((L - s) / length, 0, 1))
    return f


def satin_column(p, width, spacing=0.2, width_at=None, scale=1.0, wmin=0.6, wmax=4.0,
                 free0=False, free1=False, taper=False, closed=False):
    """satin along polyline p: needle points alternate left/right of the line,
    `spacing` mm apart along it (0.4 mm between stitches on the same side)."""
    q, s, L = _resample(p, spacing)
    if L < 0.5:
        return [np.asarray(p[-1], float)]
    nrm = _normals(q, 5)
    if width_at is not None:
        w = np.array([width_at(x, y) for x, y in q]) * scale
    else:
        w = np.full(len(q), float(width))
    w = np.clip(w, wmin, wmax)
    if len(w) > 9:   # smooth width changes
        k = np.ones(9) / 9
        w = np.convolve(np.pad(w, 9, mode='edge'), k, 'same')[9:-9]
    if taper and not closed:
        w = w * _taper(s, L, free0, free1)
    out = []
    for i in range(1, len(q) - (0 if closed else 1)):
        side = 1 if i % 2 else -1
        out.append(q[i] + nrm[i] * side * w[i] / 2)
    out.append(q[-1])
    return out


def decorate(p, style, width=1.5, step=1.5, width_at=None, width_scale=1.0,
             free0=False, free1=False):
    """needle points (without p[0]) for one traversal of line piece p"""
    p = np.asarray(p, float)
    if len(p) < 2 or style == 'run':
        return list(p[1:])
    L = float(np.sum(np.hypot(*np.diff(p, axis=0).T)))
    if L < 0.6:
        return list(p[1:])
    if style == 'triple':
        out = []
        for a, b in zip(p[:-1], p[1:]):
            out += [b, a, b]
        return out
    if style == 'satin':
        return satin_column(p, width, free0=free0, free1=free1, taper=True)
    if style == 'satin-var':
        return satin_column(p, width, width_at=width_at, scale=width_scale, wmin=0.5,
                            wmax=max(width * 1.8, 1.0), free0=free0, free1=free1, taper=True)
    q, s, L = _resample(p, step / 2.0 if style == 'zigzag' else step)
    nrm = _normals(q, 3)
    out = []
    if style == 'zigzag':
        for i in range(1, len(q) - 1):
            side = 1 if i % 2 else -1
            out.append(q[i] + nrm[i] * side * width / 2)
        out.append(q[-1])
        return out
    if style == 'blanket':
        for i in range(1, len(q)):
            out.append(q[i])
            if i < len(q) - 1:
                out += [q[i] + nrm[i] * width, q[i]]
        return out
    if style == 'feather':
        for i in range(1, len(q)):
            out.append(q[i])
            if i < len(q) - 1:
                side = 1 if i % 2 else -1
                tang = q[min(i + 1, len(q) - 1)] - q[i]
                tang = tang / (np.hypot(*tang) or 1)
                tip = q[i] + nrm[i] * side * width / 2 + tang * step * 0.6
                out += [tip, q[i]]
        return out
    if style == 'wave':
        q, s, L = _resample(p, 0.9)
        nrm = _normals(q, 5)
        lam = max(step * 2, 2.0)
        n_waves = max(1, round(L / lam))
        amp = width / 2 * np.sin(2 * math.pi * n_waves * s / L)   # zero at both ends
        pts = q + nrm * amp[:, None]
        return list(pts[1:])
    raise ValueError('unknown line style ' + style)
