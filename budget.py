"""
The trim budget: at most --max-trims jumps with trims in a design (Elena's rule for a 4x4"
hoop: 10). Painterly drawings break into many small pieces of one colour, and every piece
that cannot be reached by hidden travel costs a trim. When a design needs more, it is built
again with small pieces merged into the colour around them (a larger minimum area) until it
fits. Merging stops at 30 mm2 and never takes a whole thread colour away: the drawing must keep
its look, so a very fragmented drawing may still need a few more trims (the version with the
fewest is kept).

Used by the colour modes (handfill, both, crewel, lace). Cross-stitch has its own
--cross-max-trims.
"""
import argparse

# minimum colour piece areas tried in turn, mm2
AREA_STEPS = (12.0, 30.0)   # few steps: every try is a whole new build


def add_arguments(ap):
    ap.add_argument('--max-trims', type=int, default=10,
                    help='at most this many jumps with trims in the colour modes (hand-style fill, fill and '
                         'outline, crewel, lace): when a design needs more, small pieces of one colour are merged '
                         'into the colour around them until it fits, and in "fill and outline" the longest '
                         'outline bridges that would show become trims while the budget allows (default 10; '
                         '0 = no limit)')


def fit(build, args, trims_of, attr='min_area', start=None):
    """build(args) -> result; rebuilt with a larger args.<attr> while trims_of(result) is over
    args.max_trims. Returns (result, the value used)"""
    limit = int(getattr(args, 'max_trims', 0) or 0)
    v0 = getattr(args, attr, None) if start is None else start
    tries = [v0] + [s for s in AREA_STEPS if v0 is None or s > v0]
    best = None
    for v in tries:
        a = argparse.Namespace(**vars(args))
        setattr(a, attr, v)
        res = build(a)
        t = trims_of(res)
        if best is None:
            needed = _main_colours(res)
        elif not needed <= _all_colours(res):
            break                         # merging took a whole thread colour away: stop here
        if best is None or t < best[0]:
            best = (t, res, v)
        if not limit or t <= limit:
            break
    if best[2] != v0:
        note = f'small pieces under {best[2]:g} mm2 merged into the colour around them to keep within {limit} trims'
        stats = _stats(best[1])
        if stats is not None:
            stats['budget_note'] = note
        print('  ' + note)
    return best[1], best[2]


def _stats(res):
    return next((x for x in res if isinstance(x, dict) and 'palette' in x), None)


def _areas(res):
    st = _stats(res)
    area = {}
    for p in (st['palette'] if st else []):
        if not p.get('outline') and not p.get('base'):
            area[p['hex']] = area.get(p['hex'], 0.0) + float(p.get('area_mm2') or 0.0)
    return area


def _all_colours(res):
    return set(_areas(res))


def _main_colours(res):
    """the thread colours that matter for the look: those covering at least 3% of the colour
    area (a speck colour may go when its pieces merge), or all of them when areas are unknown"""
    area = _areas(res)
    total = sum(area.values())
    return {h for h, a in area.items() if total <= 0 or a >= 0.03 * total}
