"""
Draws the Wolf Code logo, a "wild W": a white fanged W torn by three claw marks, on the app's
indigo-to-violet tile. One geometry, every output:

  packaging/icons/wolfcode.svg         vector source (README, web)
  packaging/icons/wolfcode.png         512x512
  packaging/icons/wolfcode-256.png     256x256 (Linux .desktop / AppImage, app favicon)
  packaging/icons/wolfcode.ico         Windows (16-256 px)
  packaging/icons/wolfcode.icns        macOS (16-512 px)
  packaging/windows/wizard-*.bmp     setup.exe wizard side panel (100% and 200% scaling)
  packaging/windows/wizard-small-*.bmp  setup.exe header logo
  packaging/windows/wix-banner.bmp   .msi dialog banner   (493x58)
  packaging/windows/wix-dialog.bmp   .msi welcome/finish  (493x312)
  frontend/public/logo.png           app favicon (copied into Web/ by the UI build)

Pure Python, no dependencies. Run after changing the design: python scripts/make_icons.py
The path data printed at the end is what frontend/src/components/Logo.tsx draws.
"""
import math
import shutil
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "packaging" / "icons"
WINDOWS = ROOT / "packaging" / "windows"

# ---------------------------------------------------------------- geometry (512 x 512 tile)

BG_FROM, BG_TO = "#4f46e5", "#9333ea"
TILE = (16, 16, 496, 496, 112)  # x0, y0, x1, y1, corner radius

# Centre line of the W (four strokes A-B, B-C, C-D, D-E) and half its stroke width.
A, B, C, D, E = (104, 128), (184, 352), (256, 196), (328, 352), (408, 128)
HALF = 34


def _sub(p, q): return (p[0] - q[0], p[1] - q[1])
def _add(p, q): return (p[0] + q[0], p[1] + q[1])
def _mul(p, k): return (p[0] * k, p[1] * k)


def _unit(p):
    n = math.hypot(*p)
    return (p[0] / n, p[1] / n)


def _edges(p, q):
    """The stroke p-q's two long edges, as (west, east) lines: the strokes are near vertical."""
    d = _unit(_sub(q, p))
    n = (-d[1], d[0])
    one = (_add(p, _mul(n, HALF)), _add(q, _mul(n, HALF)))
    two = (_add(p, _mul(n, -HALF)), _add(q, _mul(n, -HALF)))
    return (one, two) if one[0][0] + one[1][0] < two[0][0] + two[1][0] else (two, one)


def _cross(l1, l2):
    (x1, y1), (x2, y2) = l1
    (x3, y3), (x4, y4) = l2
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def _at_y(line, y):
    (x1, y1), (x2, y2) = line
    return (x1 + (x2 - x1) * (y - y1) / (y2 - y1), y)


def w_outline():
    """The W as one simple (non-self-crossing) polygon, clockwise from the top-left corner:
    flat tops on the outer strokes, sharp fangs at the bottom, a sharp middle peak."""
    (w1, e1), (w2, e2), (w3, e3), (w4, e4) = (_edges(p, q) for p, q in ((A, B), (B, C), (C, D), (D, E)))
    out = [
        _at_y(w1, A[1]), _at_y(e1, A[1]),   # top of the first stroke
        _cross(e1, w2),                     # left notch
        _cross(w2, e3),                     # middle peak
        _cross(e3, w4),                     # right notch
        _at_y(w4, E[1]), _at_y(e4, E[1]),   # top of the last stroke
        _cross(e4, w3),                     # right fang
        _cross(w3, e2),                     # under the middle peak
        _cross(e2, w1),                     # left fang
    ]
    return [(round(x, 1), round(y, 1)) for x, y in out]


def claw(x, y, length=150, width=13, angle=-62):
    """One claw mark: a thin spindle, widest just before its middle."""
    a = math.radians(angle)
    d = (math.cos(a), math.sin(a))
    n = (-d[1], d[0])
    mid = _add((x, y), _mul(d, length * 0.45))
    pts = [(x, y), _add(mid, _mul(n, width / 2)), _add((x, y), _mul(d, length)), _add(mid, _mul(n, -width / 2))]
    return [(round(px, 1), round(py, 1)) for px, py in pts]


W = w_outline()
CLAWS = [claw(x, 330) for x in (268, 300, 332)]


def path_data(points):
    return "M" + " L".join(f"{x:g} {y:g}" for x, y in points) + " Z"


def svg():
    claws = "\n".join(f'      <path d="{path_data(c)}" fill="#000"/>' for c in CLAWS)
    x0, y0, x1, y1, r = TILE
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{BG_FROM}"/>
      <stop offset="1" stop-color="{BG_TO}"/>
    </linearGradient>
    <mask id="claws" maskUnits="userSpaceOnUse" x="0" y="0" width="512" height="512">
      <rect width="512" height="512" fill="#fff"/>
{claws}
    </mask>
  </defs>
  <rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="{r}" fill="url(#bg)"/>
  <path d="{path_data(W)}" fill="#fff" mask="url(#claws)"/>
</svg>
"""


# ---------------------------------------------------------------- rasterising

def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _inside(poly, x, y):
    """Even-odd point-in-polygon test."""
    hit = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def _bbox(poly):
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


W_BOX = _bbox(W)
CLAW_BOXES = [(_bbox(c), c) for c in CLAWS]
FROM, TO = _rgb(BG_FROM), _rgb(BG_TO)
WHITE = (255, 255, 255)


def in_mark(x, y):
    """True where the white W shows (inside the W, outside the claw marks). 512-unit coordinates."""
    bx0, by0, bx1, by1 = W_BOX
    if not (bx0 <= x <= bx1 and by0 <= y <= by1) or not _inside(W, x, y):
        return False
    for (cx0, cy0, cx1, cy1), c in CLAW_BOXES:
        if cx0 <= x <= cx1 and cy0 <= y <= cy1 and _inside(c, x, y):
            return False
    return True


def in_tile(x, y):
    x0, y0, x1, y1, r = TILE
    if not (x0 <= x <= x1 and y0 <= y <= y1):
        return False
    cx, cy = min(max(x, x0 + r), x1 - r), min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def gradient(t):
    return _lerp(FROM, TO, min(1.0, max(0.0, t)))


def render(width, height, sample, ss):
    """Supersampled RGBA rows. sample(x, y) in output pixels -> (r, g, b, a) with a in 0..1."""
    rows = []
    for py in range(height):
        row = bytearray()
        for px in range(width):
            r = g = b = a = 0.0
            for sy in range(ss):
                for sx in range(ss):
                    cr, cg, cb, ca = sample(px + (sx + 0.5) / ss, py + (sy + 0.5) / ss)
                    r, g, b, a = r + cr * ca, g + cg * ca, b + cb * ca, a + ca
            n = ss * ss
            row += bytes((round(r / a), round(g / a), round(b / a), round(255 * a / n))) if a else b"\0\0\0\0"
        rows.append(bytes(row))
    return rows


def icon_sampler(size):
    k = 512 / size

    def sample(px, py):
        x, y = px * k, py * k
        if not in_tile(x, y):
            return (0, 0, 0, 0)
        if in_mark(x, y):
            return (*WHITE, 1)
        return (*gradient((x + y) / 1024), 1)
    return sample


def panel_sampler(width, height, mark_size, mark_cx, mark_cy, tile=False, backdrop=None):
    """Installer art: a gradient (or plain backdrop) with the mark (or the whole tile icon) placed
    at (mark_cx, mark_cy), mark_size pixels wide."""
    k = 512 / mark_size

    def sample(px, py):
        x, y = (px - mark_cx) * k + 256, (py - mark_cy) * k + 256
        if tile:
            if 0 <= x <= 512 and 0 <= y <= 512 and in_tile(x, y):
                return (*(WHITE if in_mark(x, y) else gradient((x + y) / 1024)), 1)
            return (*backdrop, 1)
        if 0 <= x <= 512 and 0 <= y <= 512 and in_mark(x, y):
            return (*WHITE, 1)
        return (*gradient((px / width + py / height) / 2), 1)
    return sample


# ---------------------------------------------------------------- file formats

def png_bytes(rows):
    height, width = len(rows), len(rows[0]) // 4

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\0" + row for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def bmp_bytes(rows):
    """24-bit BMP (what Inno Setup and WiX dialogs take), bottom-up, rows padded to 4 bytes."""
    height, width = len(rows), len(rows[0]) // 4
    pad = (4 - width * 3 % 4) % 4
    body = bytearray()
    for row in reversed(rows):
        for i in range(0, len(row), 4):
            body += bytes((row[i + 2], row[i + 1], row[i]))  # BGR, alpha dropped (images are opaque)
        body += b"\0" * pad
    header = struct.pack("<2sIHHI", b"BM", 54 + len(body), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(body), 2835, 2835, 0, 0)
    return header + info + bytes(body)


def ico_bytes(pngs):
    """ICO with PNG-compressed entries (supported since Windows Vista)."""
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, data = b"", b""
    for size, png in pngs:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return header + entries + data


def icns_bytes(pngs):
    """ICNS with PNG entries: icp4=16, icp5=32, icp6=64, ic07=128, ic08=256, ic09=512."""
    types = {16: b"icp4", 32: b"icp5", 64: b"icp6", 128: b"ic07", 256: b"ic08", 512: b"ic09"}
    body = b"".join(types[s] + struct.pack(">I", len(p) + 8) + p for s, p in pngs if s in types)
    return b"icns" + struct.pack(">I", len(body) + 8) + body


# ---------------------------------------------------------------- outputs

def main():
    ICONS.mkdir(parents=True, exist_ok=True)
    WINDOWS.mkdir(parents=True, exist_ok=True)
    (ICONS / "wolfcode.svg").write_text(svg(), encoding="utf-8")

    pngs = {}
    for size in (512, 256, 128, 64, 48, 32, 24, 16):
        pngs[size] = png_bytes(render(size, size, icon_sampler(size), 3 if size >= 128 else 4))
        print(f"icon {size}px")
    (ICONS / "wolfcode.png").write_bytes(pngs[512])
    (ICONS / "wolfcode-256.png").write_bytes(pngs[256])
    (ICONS / "wolfcode.ico").write_bytes(ico_bytes([(s, pngs[s]) for s in (256, 128, 64, 48, 32, 24, 16)]))
    (ICONS / "wolfcode.icns").write_bytes(icns_bytes([(s, pngs[s]) for s in (16, 32, 64, 128, 256, 512)]))
    shutil.copyfile(ICONS / "wolfcode-256.png", ROOT / "frontend" / "public" / "logo.png")

    white = (255, 255, 255)
    art = {
        # Inno Setup modern wizard: side panel 164x314 at 100%, and 2x for high-DPI screens
        "wizard-164.bmp": (164, 314, panel_sampler(164, 314, 150, 82, 140)),
        "wizard-328.bmp": (328, 628, panel_sampler(328, 628, 300, 164, 280)),
        # Inno Setup header logo (top right of inner pages): the tile icon on white
        "wizard-small-55.bmp": (55, 55, panel_sampler(55, 55, 53, 27.5, 27.5, tile=True, backdrop=white)),
        "wizard-small-110.bmp": (110, 110, panel_sampler(110, 110, 106, 55, 55, tile=True, backdrop=white)),
        # WiX: banner across the top of inner dialogs (title text sits on the left, so the icon goes right)
        "wix-banner.bmp": (493, 58, panel_sampler(493, 58, 46, 463, 29, tile=True, backdrop=white)),
        # WiX: welcome/finish dialogs: the left 164 px are artwork, the text area to the right is white
        "wix-dialog.bmp": (493, 312, _wix_dialog_sampler()),
    }
    for name, (w, h, sampler) in art.items():
        (WINDOWS / name).write_bytes(bmp_bytes(render(w, h, sampler, 2)))
        print(f"{name} {w}x{h}")
    print("\nLogo.tsx path data:\n  W:", path_data(W))
    for c in CLAWS:
        print("  claw:", path_data(c))


def _wix_dialog_sampler():
    panel = panel_sampler(164, 312, 140, 82, 140)

    def sample(px, py):
        return panel(px, py) if px < 164 else (255, 255, 255, 1)
    return sample


if __name__ == "__main__":
    main()
