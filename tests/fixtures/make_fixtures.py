"""Draws the synthetic test drawings in tests/fixtures (run it again only to change them).

flower_layers.svg  Inkscape-style layers: background, fills, outlines (filled outline shapes)
flower_plain.svg   the same flower without layers: coloured shapes with black strokes (auto-layers)
"""
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def ellipse(cx, cy, rx, ry, ccw=False):
    s = 1 if ccw else 0
    return (f'M {cx + rx:.3f} {cy:.3f} A {rx:.3f} {ry:.3f} 0 1 {s} {cx - rx:.3f} {cy:.3f} '
            f'A {rx:.3f} {ry:.3f} 0 1 {s} {cx + rx:.3f} {cy:.3f} Z')


def ring(cx, cy, rx, ry, w):
    return ellipse(cx, cy, rx + w / 2, ry + w / 2) + ' ' + ellipse(cx, cy, rx - w / 2, ry - w / 2, ccw=True)


def leaf(cx, cy, L, W, ang):
    a = math.radians(ang)
    ux, uy = math.cos(a), math.sin(a)
    px, py = -uy, ux
    x0, y0 = cx - ux * L / 2, cy - uy * L / 2
    x1, y1 = cx + ux * L / 2, cy + uy * L / 2
    c1 = (cx + px * W, cy + py * W)
    c2 = (cx - px * W, cy - py * W)
    return (f'M {x0:.3f} {y0:.3f} Q {c1[0]:.3f} {c1[1]:.3f} {x1:.3f} {y1:.3f} '
            f'Q {c2[0]:.3f} {c2[1]:.3f} {x0:.3f} {y0:.3f} Z')


def band(x0, y0, x1, y1, w):
    """a straight line of width w as a filled rectangle"""
    dx, dy = x1 - x0, y1 - y0
    n = math.hypot(dx, dy)
    px, py = -dy / n * w / 2, dx / n * w / 2
    return (f'M {x0 + px:.3f} {y0 + py:.3f} L {x1 + px:.3f} {y1 + py:.3f} '
            f'L {x1 - px:.3f} {y1 - py:.3f} L {x0 - px:.3f} {y0 - py:.3f} Z')


PETALS = [(50 + 17 * math.cos(math.radians(a)), 38 + 17 * math.sin(math.radians(a)), a) for a in range(0, 360, 60)]


def petal(x, y, a, extra=0.0):
    return f'<path transform="rotate({a} {x:.3f} {y:.3f})" d="{ellipse(x, y, 10 + extra, 5.5 + extra)}"'


def fills():
    out = []
    for x, y, a in PETALS:
        out.append(petal(x, y, a) + ' fill="#f06292"/>')
    out.append(f'<path fill="#fdd835" d="{ellipse(50, 38, 8, 8)}"/>')
    out.append(f'<path fill="#66bb6a" d="{leaf(38, 76, 20, 6, -35)}"/>')
    out.append(f'<path fill="#2e7d32" d="{leaf(62, 72, 18, 5, 35)}"/>')
    out.append(f'<path fill="#42a5f5" d="{ellipse(18, 18, 6, 6)}"/>')
    return out


def outlines():
    out = []
    for x, y, a in PETALS:
        out.append(f'<path transform="rotate({a} {x:.3f} {y:.3f})" d="{ring(x, y, 10, 5.5, 1.1)}"/>')
    out.append(f'<path d="{ring(50, 38, 8, 8, 1.1)}"/>')
    out.append(f'<path d="{band(50, 46, 50, 96, 1.3)}"/>')
    out.append(f'<path d="{leaf(38, 76, 20, 6, -35)} {leaf(38, 76, 18.5, 4.8, -35)}" fill-rule="evenodd"/>')
    out.append(f'<path d="{band(30, 82, 46, 70, 0.5)}"/>')        # thin vein
    out.append(f'<path d="{ring(62, 72, 9, 2.5, 0.9)}" transform="rotate(35 62 72)"/>')
    out.append(f'<path d="{ring(18, 18, 6, 6, 0.9)}"/>')
    for i in range(5):                                             # solid dots (blobs)
        out.append(f'<path d="{ellipse(80 + 3 * (i % 2), 15 + 4 * i, 1.2, 1.2)}"/>')
    out.append(f'<path d="{band(70, 90, 92, 90, 0.4)}"/>')         # a separate thin line
    return out


def layered():
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        'viewBox="0 0 100 100" width="100mm" height="100mm">\n'
        '<g id="background" inkscape:groupmode="layer" inkscape:label="background">'
        '<path fill="#ffffff" d="M 0 0 H 100 V 100 H 0 Z"/></g>\n'
        '<g id="fills" inkscape:groupmode="layer" inkscape:label="fills">\n' + '\n'.join(fills()) + '\n</g>\n'
        '<g id="outlines" inkscape:groupmode="layer" inkscape:label="outlines" fill="#000000">\n'
        + '\n'.join(outlines()) + '\n</g>\n</svg>\n')


def plain():
    shapes = []
    for x, y, a in PETALS:
        shapes.append(petal(x, y, a) + ' fill="#f06292" stroke="#111111" stroke-width="1.1"/>')
    shapes.append(f'<path fill="#fdd835" stroke="#111111" stroke-width="1.1" d="{ellipse(50, 38, 8, 8)}"/>')
    shapes.append('<path fill="none" stroke="#111111" stroke-width="1.3" d="M 50 46 L 50 96"/>')
    shapes.append(f'<path fill="#66bb6a" stroke="#111111" stroke-width="1.0" d="{leaf(38, 76, 20, 6, -35)}"/>')
    shapes.append(f'<path fill="#2e7d32" stroke="#111111" stroke-width="0.9" d="{leaf(62, 72, 18, 5, 35)}"/>')
    shapes.append(f'<path fill="#42a5f5" stroke="#111111" stroke-width="0.9" d="{ellipse(18, 18, 6, 6)}"/>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100mm" height="100mm">\n'
            '<rect x="0" y="0" width="100" height="100" fill="#fffdf5"/>\n' + '\n'.join(shapes) + '\n</svg>\n')


if __name__ == '__main__':
    for name, text in (('flower_layers.svg', layered()), ('flower_plain.svg', plain())):
        with open(os.path.join(HERE, name), 'w', newline='\n') as f:
            f.write(text)
        print('wrote', name)
