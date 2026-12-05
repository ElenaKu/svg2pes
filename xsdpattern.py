"""
xsdpattern.py - read hand cross-stitch charts saved by Pattern Maker for Cross Stitch (.xsd).

Returns the chart as plain data that crossstitch.py turns into a machine
cross-stitch PES:

    chart = read_xsd(open('pattern.xsd', 'rb').read())
    chart['width'], chart['height']   # grid size in cells
    chart['cells']                    # numpy int array [rows, cols], palette index, -1 = empty
    chart['palette']                  # [{'brand', 'number', 'name', 'hex', 'rgb', 'blend'}, ...]
                                      # blend: [] or the threads sewn together in one needle,
                                      # [{'brand', 'number', 'strands'}, ...]; rgb is then the mixed colour
    chart['lines']                    # back/straight stitches [(x1, y1, x2, y2, palindex), ...], cell units
    chart['knots']                    # french knots / beads [(x, y, palindex), ...], cell units
    chart['parts']                    # half / quarter / petite stitches folded into cells (count)

Half, quarter and petite stitches become full crosses in the cells that have no
full cross (machine crosses can not be split). The .xsd layout is proprietary;
the offsets used here follow the reverse-engineered description of the format
by the Embroiderly project (github.com/embroidery-space/embroiderly).

Pure Python + numpy, so it also runs in the browser (Pyodide).
"""
import struct

import numpy as np

SIGNATURE = 0x0510
PALETTE_SLOTS = 240          # format tables always hold 240 entries
STITCH_TYPES = 9             # notes per palette item
EMPTY = 15                   # high byte of an empty cell


class XsdError(ValueError):
    pass


class _Reader:
    def __init__(self, data):
        self.b = data
        self.p = 0

    def skip(self, n):
        self.p += n
        if self.p > len(self.b):
            raise XsdError('unexpected end of the .xsd file')

    def take(self, n):
        if self.p + n > len(self.b):
            raise XsdError('unexpected end of the .xsd file')
        s = self.b[self.p:self.p + n]
        self.p += n
        return s

    def u8(self):
        return self.take(1)[0]

    def u16(self):
        return struct.unpack('<H', self.take(2))[0]

    def u32(self):
        return struct.unpack('<I', self.take(4))[0]

    def i32(self):
        return struct.unpack('<i', self.take(4))[0]

    def text(self, n):
        raw = self.take(n + 1).split(b'\0', 1)[0]
        try:
            return raw.decode('utf-8')
        except UnicodeDecodeError:
            return raw.decode('cp1251', 'replace')

    def rgb(self):
        return tuple(self.take(3))


def _i32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _rotl(v, n):
    v &= 0xFFFFFFFF
    n %= 32
    return _i32(((v << n) | (v >> (32 - n))) & 0xFFFFFFFF) if n else _i32(v)


def _palette(r):
    n = r.u16()
    pal = []
    for _ in range(n):
        r.skip(2)
        brand = r.u8()
        number = r.text(10)
        name = r.text(40)
        rgb = r.rgb()
        r.skip(1)
        nb = r.u16()
        if nb > 4:
            raise XsdError('not a Pattern Maker v4+ chart (bad palette)')
        blend = []
        for k in range(4):               # blend colours: brand id + thread number
            b_brand = r.u8()
            b_num = r.text(10)
            if k < nb:
                blend.append(dict(brand=b_brand, number=b_num, strands=0))
        for k in range(4):
            st = r.u8()
            if k < nb:
                blend[k]['strands'] = st
        r.skip(4 + 4 + 2)                # bead flag + bead size + padding
        pal.append(dict(brand=brand, number=number, name=name, rgb=rgb, hex='#%02X%02X%02X' % rgb,
                        blend=blend))
    r.skip(2 * n)                        # palette item positions
    for _ in range(n * STITCH_TYPES):    # notes
        r.skip(r.u16())
    r.skip(16 * n)                       # strands per stitch type
    return pal


def _skip_formats(r, n):
    r.skip(10 * PALETTE_SLOTS)           # symbol formats
    r.skip(10 * PALETTE_SLOTS)           # back stitch formats
    r.skip(4 * PALETTE_SLOTS)            # unknown
    r.skip(10 * PALETTE_SLOTS * 2)       # special + straight stitch formats
    r.skip(10 * PALETTE_SLOTS * 2)       # french knot + bead formats
    r.skip(53 * PALETTE_SLOTS)           # fonts
    r.skip(12 * n)                       # symbols


def _skip_settings(r):
    r.skip(33 + 20)                      # default stitch font
    r.skip(33 + 6 + 10)                  # print font
    r.skip(2 * 6 + 4 + 2)                # view settings
    r.skip(2 * 120 + 12 + 6 + 2)         # page header/footer, margins, page flags
    r.skip(4 + 4 * 10 + 12)              # grid
    r.skip(41 + 3 + 65)                  # fabric colour
    r.skip(41 * 3 + 201 + 2049)          # title, author, company, copyright, notes
    r.skip(6 + 41 + 206)                 # fabric kind
    r.skip(2 * 7 + 2 * 13 + 2 * 3 + 4 + 2)   # stitch settings
    r.skip(2 * 9 + 6 + 2 * 4)            # symbol settings
    r.skip(16412 + 512)                  # library info, machine export info


def _cells(r, total):
    seed = [r.i32() for _ in range(4)]
    b = b''.join(struct.pack('<i', s) for s in seed)
    key = _i32((((((seed[0] << 8) | b[5]) << 8) | b[10]) << 8) | (seed[3] & 0xFF))
    rots = [(struct.unpack_from('<I', b, (i // 4) * 4)[0] >> (i % 4)) % 32 for i in range(16)]
    out = []
    k = 0
    while len(out) < total:
        n = r.u32()
        if n == 0:
            continue
        raw = struct.unpack('<%di' % n, r.take(4 * n))
        dec = []
        for v in raw:
            dec.append(_i32(v ^ key ^ seed[0]))
            key = _rotl(key, rots[k])
            seed[0] = _i32(seed[0] + seed[1])
            k = (k + 1) % 16
        i = 0
        while i < n:
            count = 1
            if dec[i] & 0x40000000:
                count = (dec[i] & 0x3FFFFFFF) >> 16
                i += 1
            out.extend([dec[i]] * count)
            i += 1
    return out[:total]


def _joints(r, count, palette_size):
    lines, knots = [], []
    for _ in range(count):
        kind = r.u16()
        if kind == 1:                    # french knot
            r.skip(2)
            x, y = r.u16() / 2, r.u16() / 2
            r.skip(4)
            pi = r.u8()
            r.skip(1)
            knots.append((x, y, pi))
        elif kind in (2, 5):             # back / straight stitch
            r.skip(2)
            x1, y1, x2, y2 = (r.u16() / 2 for _ in range(4))
            pi = r.u8()
            r.skip(1)
            lines.append((x1, y1, x2, y2, pi))
        elif kind == 3:                  # curve (skipped)
            r.skip(3)
            r.skip(4 * r.u16())
        elif kind == 4:                  # special stitch (skipped)
            r.skip(23)
        elif kind == 6:                  # bead
            r.skip(2)
            x, y = r.u16() / 2, r.u16() / 2
            pi = r.u8()
            r.skip(3)
            knots.append((x, y, pi))
        else:
            raise XsdError(f'unknown stitch kind {kind} in the .xsd file')
    lines = [l for l in lines if l[4] < palette_size]
    knots = [k for k in knots if k[2] < palette_size]
    return lines, knots


def _skip_special_models(r):
    r.skip(2)
    for _ in range(r.u16()):
        if r.u16() != 4:
            continue
        r.skip(2)
        if r.take(4) != b'sps1':
            continue
        r.skip(512 + 2)
        for i in range(3):
            r.skip(10)
            if r.u16() != SIGNATURE:
                break
            n = r.u16()
            if n:
                _joints(r, n, 1 << 30)


def read_xsd(data):
    """Parse the bytes of a Pattern Maker .xsd chart (see the module docstring)."""
    if len(data) < 800:
        raise XsdError('file too small for a Pattern Maker .xsd chart')
    r = _Reader(bytes(data))
    if r.u16() != SIGNATURE:
        raise XsdError('not a Pattern Maker .xsd chart (only Pattern Maker v4 and newer are supported)')
    r.skip(4 + 8 + 727)
    w, h = r.u16(), r.u16()
    if not (0 < w <= 2000 and 0 < h <= 2000):
        raise XsdError(f'bad chart size {w} x {h}')
    n_small = r.u32()
    n_joints = r.u16()
    fabric_count = r.u16()
    r.skip(2 + 6)
    palette = _palette(r)
    _skip_formats(r, len(palette))
    _skip_settings(r)
    data_cells = _cells(r, w * h)
    small = [r.take(10) for _ in range(n_small)]

    cells = np.full((h, w), -1, np.int32)
    parts = 0
    npal = len(palette)
    for idx, v in enumerate(data_cells):
        hi = (v >> 24) & 0xFF
        if hi == EMPTY:
            continue
        y, x = divmod(idx, w)
        if hi == 0:
            pi = (v >> 16) & 0xFF
            if pi < npal:
                cells[y, x] = pi
            continue
        pos = (v >> 16) & 0x7FFF
        if pos >= len(small):
            continue
        sb = small[pos]
        # half stitches first, then quarters / petites: the colour with the most coverage wins
        votes = {}
        for bit, pidx, weight in ((1, 2, 2), (2, 3, 2), (4, 4, 1), (8, 5, 1), (16, 6, 1), (32, 7, 1)):
            if sb[0] & bit:
                votes[sb[pidx]] = votes.get(sb[pidx], 0) + weight
        for bit, pidx in ((1, 4), (2, 5), (4, 6), (8, 7)):
            if sb[1] & bit:
                votes[sb[pidx]] = votes.get(sb[pidx], 0) + 1
        votes = {k: v for k, v in votes.items() if k < npal}
        if votes:
            cells[y, x] = max(votes, key=lambda k: (votes[k], -k))
            parts += 1

    lines, knots = [], []
    try:
        _skip_special_models(r)
        lines, knots = _joints(r, n_joints, npal)
    except (XsdError, struct.error):
        pass                             # crosses are still usable without the back stitches
    return dict(width=w, height=h, fabric_count=fabric_count, palette=palette, cells=cells,
                lines=lines, knots=knots, parts=parts)


if __name__ == '__main__':
    import sys
    ch = read_xsd(open(sys.argv[1], 'rb').read())
    print(f"{ch['width']} x {ch['height']} cells, fabric {ch['fabric_count']} ct, "
          f"{int((ch['cells'] >= 0).sum())} crosses ({ch['parts']} from part stitches), "
          f"{len(ch['lines'])} back stitches, {len(ch['knots'])} knots")
    for i, p in enumerate(ch['palette']):
        bl = ' + '.join(f"{b['number']}x{b['strands']}" for b in p['blend'])
        print(f"  {i:2d} {p['hex']} {p['number']:>8} {p['name']}{' BLEND ' + bl if bl else ''}  crosses {int((ch['cells'] == i).sum())}, "
              f"lines {sum(1 for l in ch['lines'] if l[4] == i)}")
