"""Golden output check: the converter must give exactly the same files after a refactoring.

    python tests/golden.py record [--extra DIR] [-o golden.json]   write the fingerprints
    python tests/golden.py check  [--extra DIR] [-o golden.json]   compare with them

Every case runs a mode on an input and keeps a SHA-256 of what the user gets: the PES (and
the other formats), the JSON the website shows (web/core.py), and for some cases the files and
the report the command line writes. Timings are left out. Runs with PYTHONHASHSEED=0.

Inputs: the synthetic drawings in tests/fixtures (they are in the repository), and with --extra
any .svg / .xsd files in DIR (your own drawings, never committed: the record of them stays on
your computer, in a JSON file next to them unless -o says otherwise).
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# the converter to test: this repository, or SVG2PES_ROOT (CI runs a copy of these tests on the base branch)
ROOT = os.environ.get('SVG2PES_ROOT') or os.path.dirname(HERE)
sys.path[:0] = [ROOT, os.path.join(ROOT, 'web')]
FIXTURES = os.path.join(HERE, 'fixtures')
DEFAULT_RECORD = os.path.join(HERE, 'golden.json')

VOLATILE = {'seconds'}          # stats that are timings, not results
FORMATS = ('dst', 'jef', 'exp', 'vp3', 'xxx', 'pec')

# (case name, input file name in tests/fixtures, options)
SVG_CASES = [
    ('outlines', 'flower_layers.svg', {}),
    ('outlines-bridge', 'flower_layers.svg', {'bridge': 1.5}),
    ('outlines-passes2', 'flower_layers.svg', {'passes': 2}),
    ('line-triple', 'flower_layers.svg', {'line': 'triple'}),
    ('line-satin', 'flower_layers.svg', {'line': 'satin', 'blob_width': 3.0}),
    ('line-filigree', 'flower_layers.svg', {'line': 'filigree', 'blob_width': 3.0}),
    ('line-stem', 'flower_layers.svg', {'line': 'stem', 'blob_width': 3.0}),
    ('fill-auto', 'flower_layers.svg', {'fill': 'auto'}),
    ('fill-tatami', 'flower_layers.svg', {'fill': 'tatami'}),
    ('fill-spiral', 'flower_layers.svg', {'fill': 'spiral'}),
    ('fill-applique', 'flower_layers.svg', {'fill': 'applique', 'applique_min': 5.0}),
    ('handfill', 'flower_layers.svg', {'mode': 'handfill'}),
    ('handfill-hatch', 'flower_layers.svg', {'mode': 'handfill', 'hand_style': 'hatch'}),
    ('handfill-satin', 'flower_layers.svg', {'mode': 'handfill', 'hand_style': 'satin'}),
    ('both', 'flower_layers.svg', {'mode': 'both'}),
    ('both-madeira', 'flower_layers.svg', {'mode': 'both', 'threads': 'madeira-polyneon'}),
    ('cross', 'flower_layers.svg', {'mode': 'cross'}),
    ('cross-outline', 'flower_layers.svg', {'mode': 'cross-outline'}),
    ('cross-lines', 'flower_layers.svg', {'mode': 'cross-lines'}),
    ('crewel', 'flower_layers.svg', {'mode': 'crewel'}),
    ('lace', 'flower_layers.svg', {'mode': 'lace'}),
    ('area-applique', 'flower_layers.svg', {'area_style': '#f06292=applique'}),
    ('area-satin-both', 'flower_layers.svg', {'mode': 'both', 'area_style': '#66bb6a=satin;#fdd835=tatami'}),
    ('plain-outlines', 'flower_plain.svg', {}),
    ('plain-both', 'flower_plain.svg', {'mode': 'both'}),
    ('plain-cross', 'flower_plain.svg', {'mode': 'cross'}),
    ('hoopings', 'flower_layers.svg', {'mode': 'both', 'hoopings': True, 'size': 160.0}),
    ('hoopings-cross', 'flower_layers.svg', {'mode': 'cross', 'hoopings': True, 'size': 150.0}),
    ('tiles-cross', 'flower_layers.svg', {'mode': 'cross', 'tiles': True, 'size': 150.0}),
]
# modes run on every extra .svg / .xsd file
EXTRA_SVG = [('outlines', {}), ('fill-auto', {'fill': 'auto'}), ('both', {'mode': 'both'}),
             ('cross', {'mode': 'cross'}), ('crewel', {'mode': 'crewel'}), ('lace', {'mode': 'lace'})]
EXTRA_XSD = [('cross', {}), ('satin', {'chart_style': 'satin'}), ('stem', {'chart_style': 'stem'}),
             ('region', {'chart_region': '0,0,30,30'}), ('tiles', {'tiles': True, 'size': 200.0})]
# command-line runs: (case name, input, extra arguments)
CLI_CASES = [
    ('cli-outlines', 'flower_layers.svg', []),
    ('cli-both', 'flower_layers.svg', ['--mode', 'both']),
    ('cli-cross', 'flower_layers.svg', ['--mode', 'cross']),
    ('cli-crewel', 'flower_layers.svg', ['--mode', 'crewel']),
    ('cli-lace', 'flower_layers.svg', ['--mode', 'lace']),
    ('cli-dst', 'flower_layers.svg', ['--format', 'dst']),
    ('cli-hoopings', 'flower_layers.svg', ['--mode', 'both', '--hoopings', '--size', '160']),
    ('cli-tiles', 'flower_layers.svg', ['--mode', 'cross', '--tiles', '--size', '150']),
]


def sha(data):
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()[:16]


def zip_content(data):
    """a ZIP's member names and contents; the ZIP itself carries the time it was made"""
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return b''.join(n.encode() + b'\0' + stable(n, z.read(n)) for n in sorted(z.namelist()))


def stable(name, data):
    """file bytes without the date and time some formats write into their header"""
    if name.lower().endswith('.jef'):
        return data[:8] + b'0' * 14 + data[22:]       # JEF: yyyymmddhhmmss at byte 8
    if name.lower().endswith('.zip'):
        return zip_content(data)
    return data


def scrub(v):
    """the result without timings, ready to hash"""
    if isinstance(v, dict):
        return {k: (sha(zip_content(base64.b64decode(x))) if k == 'zip' and isinstance(x, str) else scrub(x))
                for k, x in v.items() if k not in VOLATILE}
    if isinstance(v, (list, tuple)):
        return [scrub(x) for x in v]
    return v


def web_case(path, opts):
    import core
    res = core.convert(path, core.clean_options(dict(opts)))
    out = {'json': sha(json.dumps(scrub(res), sort_keys=True, default=str))}
    if res.get('pes'):
        out['pes'] = sha(base64.b64decode(res['pes']))
        for fmt in FORMATS:
            out[fmt] = sha(stable('x.' + fmt, base64.b64decode(core.export({'format': fmt, 'pes': res['pes']})['data'])))
        pes_file = os.path.join(_TMP, 'view.pes')
        with open(pes_file, 'wb') as f:
            f.write(base64.b64decode(res['pes']))
        out['view'] = sha(json.dumps(scrub(core.view_pes(pes_file)), sort_keys=True, default=str))
    if res.get('hoopings'):
        hp = res['hoopings']
        out['parts'] = [sha(base64.b64decode(p['pes'])) for p in hp['parts']]
        out['zip_dst'] = sha(zip_content(base64.b64decode(
            core.export({'format': 'dst', 'base': 'design', 'hoopings': hp})['data'])))
    st = res.get('stats') or {}
    out['summary'] = {k: st[k] for k in ('stitches', 'trims', 'jumps', 'colors') if k in st}
    return out


def inspect_case(path):
    import core
    return {'json': sha(json.dumps(scrub(core.inspect(path)), sort_keys=True, default=str))}


TIMING = re.compile(r'\d+(\.\d+)? s\b')


def cli_case(path, args):
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, os.path.basename(path))
        with open(path, 'rb') as f, open(src, 'wb') as g:
            g.write(f.read())
        p = subprocess.run([sys.executable, os.path.join(ROOT, 'svg2pes.py'), src] + args,
                           capture_output=True, text=True, cwd=d)
        if p.returncode:
            return {'error': p.stderr.strip().splitlines()[-1:]}
        out = {'stdout': sha(TIMING.sub('<t>', p.stdout.replace(d, '<dir>')))}
        for name in sorted(os.listdir(d)):
            if name != os.path.basename(path):
                with open(os.path.join(d, name), 'rb') as f:
                    data = f.read()
                out[name] = sha(stable(name, data))
        return out


def run_all(extra=None, only=None):
    res = {}

    def go(name, fn, *a):
        if only and not re.search(only, name):
            return
        print(f'  {name} ...', end='', flush=True)
        try:
            res[name] = fn(*a)
        except Exception as e:  # noqa: BLE001 - an error is a result too
            res[name] = {'error': f'{type(e).__name__}: {e}'}
        print(' error' if 'error' in res[name] else ' ok', flush=True)

    if extra is None:
        for name, fname, opts in SVG_CASES:
            go(name, web_case, os.path.join(FIXTURES, fname), opts)
        for fname in ('flower_layers.svg', 'flower_plain.svg'):
            go('inspect-' + fname, inspect_case, os.path.join(FIXTURES, fname))
        for name, fname, args in CLI_CASES:
            go(name, cli_case, os.path.join(FIXTURES, fname), args)
    else:
        for fname in sorted(os.listdir(extra)):
            path = os.path.join(extra, fname)
            if not os.path.isfile(path):
                continue
            with open(path, 'rb') as f:
                head = f.read(2)
            if head == b'\x10\x05' or fname.lower().endswith('.xsd'):
                tmp = path if fname.lower().endswith('.xsd') else _as_xsd(path)
                for name, opts in EXTRA_XSD:
                    go(f'{fname}:{name}', web_case, tmp, opts)
            elif fname.lower().endswith('.svg') or head == b'<?' or head == b'<s':
                tmp = path if fname.lower().endswith('.svg') else _as_svg(path)
                for name, opts in EXTRA_SVG:
                    go(f'{fname}:{name}', web_case, tmp, opts)
    return res


_TMP = tempfile.mkdtemp(prefix='golden_')


def _as_xsd(path):
    """uploads keep no extension; the converter recognises charts by .xsd"""
    dst = os.path.join(_TMP, os.path.basename(path) + '.xsd')
    if not os.path.exists(dst):
        with open(path, 'rb') as f, open(dst, 'wb') as g:
            g.write(f.read())
    return dst


def _as_svg(path):
    dst = os.path.join(_TMP, os.path.basename(path) + '.svg')
    if not os.path.exists(dst):
        with open(path, 'rb') as f, open(dst, 'wb') as g:
            g.write(f.read())
    return dst


def main():
    if os.environ.get('PYTHONHASHSEED') != '0':
        # some routes visit sets of nodes whose keys hold strings, and string hashes change
        # with every Python start; a fixed seed makes the output repeatable (see TODO.md)
        os.environ['PYTHONHASHSEED'] = '0'
        os.execv(sys.executable, [sys.executable] + sys.argv)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('action', choices=['record', 'check'])
    ap.add_argument('--extra', help='a folder of your own .svg / .xsd files (not committed)')
    ap.add_argument('-o', '--record-file', help='fingerprint file (default tests/golden.json, '
                                                 'or golden_extra.json in the --extra folder)')
    ap.add_argument('-k', '--only', help='run only the cases whose name matches this regular expression')
    a = ap.parse_args()
    rec = a.record_file or (os.path.join(a.extra, 'golden_extra.json') if a.extra else DEFAULT_RECORD)
    res = run_all(a.extra, a.only)
    if a.action == 'record':
        old = {}
        if a.only and os.path.exists(rec):
            with open(rec) as f:
                old = json.load(f)
        old.update(res)
        with open(rec, 'w', newline='\n') as f:
            json.dump(old, f, indent=1, sort_keys=True)
            f.write('\n')
        print(f'recorded {len(res)} cases in {rec}')
        return 0
    with open(rec) as f:
        want = json.load(f)
    bad = []
    for name, got in res.items():
        if name not in want:
            bad.append(f'{name}: not in the record')
        elif got != want[name]:
            diff = sorted(k for k in set(got) | set(want[name]) if got.get(k) != want[name].get(k))
            bad.append(f'{name}: differs in {", ".join(diff)}')
    if bad:
        print('\n'.join(['DIFFERENT:'] + bad))
        return 1
    print(f'all {len(res)} cases are the same as in {rec}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
