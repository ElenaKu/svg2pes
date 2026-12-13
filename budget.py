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
import io
import os
import sys

# minimum colour piece areas tried in turn, mm2
AREA_STEPS = (12.0, 30.0)   # few steps: every try is a whole new build


def add_arguments(ap):
    ap.add_argument('--max-trims', type=int, default=10,
                    help='at most this many jumps with trims in the colour modes (hand-style fill, fill and '
                         'outline, crewel, lace): when a design needs more, small pieces of one colour are merged '
                         'into the colour around them until it fits, and in "fill and outline" the longest '
                         'outline bridges that would show become trims while the budget allows (default 10; '
                         '0 = no limit)')
    ap.add_argument('--fit-jobs', type=int, default=None,
                    help='when the trim budget may need the design built again, build the next tries at the same '
                         'time on this many processor cores, so a design that needs them waits only for the slowest '
                         '(same result; command line only). Default: up to 4, one core less than the computer has; 1 = one try after another '
                         '(the folder batch uses 1, its designs already share the cores)')


def cli_jobs(args):
    """--fit-jobs for a command-line run: the cores to use when it was left out"""
    if getattr(args, 'fit_jobs', None) is None:
        args.fit_jobs = max(1, min(4, (os.cpu_count() or 1) - 1))
    return args.fit_jobs


class Tries:
    """the builds of a fit, in order: tries[i] is build(arg_list[i]). Built when first asked for,
    one after another; with jobs > 1 the later tries start at once in other processes, so a fit
    that needs them waits only for the slowest, and the ones it never asks for are stopped
    (close()). The result is the same either way: every try is built from its own options alone.
    Random satin draws from one random sequence through all tries, so with it every try is built
    here, in turn."""

    def __init__(self, build, arg_list, jobs=1):
        import randsatin
        self.build, self.arg_list = build, list(arg_list)
        self.done, self.procs = {}, {}
        jobs = int(jobs or 1)
        if jobs > 1 and len(self.arg_list) > 1 and not randsatin.active():
            import multiprocessing as mp
            import pesio
            ctx = mp.get_context('spawn')     # the same on Windows and Linux
            settings = dict(TIE_MM=pesio.TIE_MM, DROP_SHORT=pesio.DROP_SHORT)
            for i in range(1, min(len(self.arg_list), jobs)):
                here, there = ctx.Pipe(duplex=False)
                p = ctx.Process(target=_try_in_process, args=(there, build, self.arg_list[i], settings), daemon=True)
                p.start()
                there.close()
                self.procs[i] = (p, here)

    def __len__(self):
        return len(self.arg_list)

    def __getitem__(self, i):
        if i not in self.done:
            if i in self.procs:
                p, conn = self.procs.pop(i)
                try:
                    ok, res, out = conn.recv()
                except EOFError:          # the process died (out of memory?): build it here
                    ok, res, out = True, self.build(self.arg_list[i]), ''
                p.join()
                sys.stdout.write(out)
                if not ok:
                    raise res
            else:
                res = self.build(self.arg_list[i])
            self.done[i] = res
        return self.done[i]

    def close(self):
        for p, conn in self.procs.values():
            p.terminate()
            p.join()
            conn.close()
        self.procs.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _try_in_process(conn, build, args, settings):
    """one try of Tries in its own process: the result and what it printed go back to the fit"""
    import pesio
    for k, v in settings.items():
        setattr(pesio, k, v)
    _lower_priority()                     # the try the fit needs first keeps the processor
    out = io.StringIO()
    sys.stdout = out
    try:
        res = (True, build(args))
    except BaseException as e:            # SystemExit too: the fit raises it when it asks for this try
        res = (False, e)
    conn.send((res[0], res[1], out.getvalue()))
    conn.close()


def _lower_priority():
    try:
        if os.name == 'nt':
            import ctypes
            k = ctypes.windll.kernel32
            k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)     # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(5)
    except Exception:
        pass


def fit(build, args, trims_of, attr='min_area', start=None):
    """build(args) -> result; rebuilt with a larger args.<attr> while trims_of(result) is over
    args.max_trims. Returns (result, the value used)"""
    limit = int(getattr(args, 'max_trims', 0) or 0)
    v0 = getattr(args, attr, None) if start is None else start
    tries = [v0] + [s for s in AREA_STEPS if v0 is None or s > v0]
    if not limit:
        tries = tries[:1]
    arg_list = []
    memo = {}     # what every try builds the same (the outline graph: handfill.build_both)
    for v in tries:
        a = argparse.Namespace(**vars(args))
        setattr(a, attr, v)
        a._fit_memo = memo
        arg_list.append(a)
    best = None
    with Tries(build, arg_list, getattr(args, 'fit_jobs', None) or 1) as built:
        for v, i in zip(tries, range(len(built))):
            res = built[i]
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
