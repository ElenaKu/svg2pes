"""
qc.py - quality check of a finished embroidery file against limits for selling it
(home single-needle machines, 4x4" hoop): stitches, thread colours, trims, shortest stitch.

    py qc.py design.pes [more.pes ...]           # prints the numbers and PASS / REVIEW

cross_batch.py uses check() to sort the files of a batch into ready/ and review/.
"""
import math
import sys

import pyembroidery as pe

# default limits (cross_batch.py --qc-* options change them)
# max_short: a few stitches under min_stitch do no harm (one tiny step does not knot the thread or
# make a hole); the file is sent to review only when there are more than this many
LIMITS = dict(stitches=13000, colors=8, trims=20, min_stitch=0.8, max_short=10)


def stitches_word(n):
    """'1 stitch', '5 stitches'"""
    return f"{n} stitch" if n == 1 else f"{n} stitches"


def measure(pattern):
    """numbers of an EmbPattern (or a path to any file pyembroidery reads):
    stitches, colors (thread changes + 1), trims (cuts inside a colour: a trim that is not just
    before a thread change or the end), min_stitch (mm, shortest needle move between two
    stitches, exact repeats in the same hole left out), short (stitches under LIMITS min_stitch)"""
    if isinstance(pattern, str):
        pattern = pe.read(pattern)
    st = pattern.stitches
    n, trims, colors, short = 0, 0, 1, 0
    min_len = math.inf
    prev = None
    for k, (x, y, c) in enumerate(st):
        c &= pe.COMMAND_MASK
        if c == pe.STITCH:
            n += 1
            if prev is not None:
                d = math.hypot(x - prev[0], y - prev[1]) / 10.0
                if d > 0.05:
                    min_len = min(min_len, d)
                    if d < LIMITS['min_stitch'] - 1e-6:
                        short += 1
            prev = (x, y)
        elif c in (pe.JUMP, pe.TRIM):
            prev = None
            if c == pe.TRIM:
                nxt = next((s[2] & pe.COMMAND_MASK for s in st[k + 1:]
                            if s[2] & pe.COMMAND_MASK not in (pe.TRIM, pe.JUMP)), pe.END)
                if nxt == pe.STITCH:
                    trims += 1
        elif c == pe.COLOR_CHANGE:
            prev = None
            colors += 1
    return dict(stitches=n, colors=colors, trims=trims,
                min_stitch=round(min_len, 2) if min_len < math.inf else 0.0, short=short)


def check(numbers, limits=None):
    """[reasons the file fails], empty = it passes"""
    lim = dict(LIMITS, **(limits or {}))
    bad = []
    if numbers['stitches'] > lim['stitches']:
        bad.append(f"{numbers['stitches']} stitches > {lim['stitches']}")
    if numbers['colors'] > lim['colors']:
        bad.append(f"{numbers['colors']} colours > {lim['colors']}")
    if numbers['trims'] > lim['trims']:
        bad.append(f"{numbers['trims']} trims > {lim['trims']}")
    if numbers['short'] > lim['max_short']:
        bad.append(f"{stitches_word(numbers['short'])} shorter than {lim['min_stitch']:g} mm "
                   f"(shortest {numbers['min_stitch']:g}; up to {lim['max_short']} are fine)")
    return bad


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    for f in sys.argv[1:]:
        m = measure(f)
        bad = check(m)
        print(f"{f}: {m['stitches']} stitches, {m['colors']} colours, {m['trims']} trims, "
              f"shortest stitch {m['min_stitch']:g} mm ({m['short']} under {LIMITS['min_stitch']:g}) -> " + ('PASS' if not bad else 'REVIEW: ' + '; '.join(bad)))


if __name__ == '__main__':
    main()
