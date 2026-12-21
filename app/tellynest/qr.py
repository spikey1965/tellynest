"""A small QR code maker (byte mode, error correction M, versions 1-10), so a code can be shown with nothing loaded from outside.
From Library Doctor (same author). Follows ISO/IEC 18004, as in Project Nayuki's reference."""
_QR_ECC_M = [-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26]        # error correction codewords per block, by version
_QR_BLK_M = [-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5]                  # number of blocks, by version

def _qr_raw_modules(ver):
    r = (16 * ver + 128) * ver + 64
    if ver >= 2:
        na = ver // 7 + 2
        r -= (25 * na - 10) * na - 55
        if ver >= 7: r -= 36
    return r

def _qr_data_codewords(ver):
    return _qr_raw_modules(ver) // 8 - _QR_ECC_M[ver] * _QR_BLK_M[ver]

def _qr_mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z

def _qr_rs_divisor(deg):
    res = [0] * (deg - 1) + [1]; root = 1
    for _ in range(deg):
        for j in range(deg):
            res[j] = _qr_mul(res[j], root)
            if j + 1 < deg: res[j] ^= res[j + 1]
        root = _qr_mul(root, 0x02)
    return res

def _qr_rs_remainder(data, div):
    res = [0] * len(div)
    for b in data:
        f = b ^ res.pop(0); res.append(0)
        for i, coef in enumerate(div): res[i] ^= _qr_mul(coef, f)
    return res

def qr_matrix(text):
    """The QR code for `text` as a list of rows of booleans (True = dark)."""
    data = text.encode("utf-8")
    ver = next((v for v in range(1, 11) if 4 + (8 if v < 10 else 16) + 8 * len(data) <= _qr_data_codewords(v) * 8), None)
    if ver is None: raise ValueError("too long for a QR code here")
    bits = []
    def put(val, n): bits.extend((val >> i) & 1 for i in reversed(range(n)))
    put(4, 4); put(len(data), 8 if ver < 10 else 16)
    for b in data: put(b, 8)
    cap = _qr_data_codewords(ver) * 8
    put(0, min(4, cap - len(bits)))
    put(0, (8 - len(bits) % 8) % 8)
    pad = 0xEC
    while len(bits) < cap: put(pad, 8); pad ^= 0xEC ^ 0x11
    cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    # error correction + interleaving
    nb, el = _QR_BLK_M[ver], _QR_ECC_M[ver]; raw = _qr_raw_modules(ver) // 8
    nshort, slen = nb - raw % nb, raw // nb
    div = _qr_rs_divisor(el); blocks = []; k = 0
    for i in range(nb):
        dat = cw[k:k + slen - el + (0 if i < nshort else 1)]; k += len(dat)
        ecc = _qr_rs_remainder(dat, div)
        if i < nshort: dat = dat + [0]
        blocks.append(dat + ecc)
    allcw = [blk[i] for i in range(len(blocks[0])) for j, blk in enumerate(blocks) if i != slen - el or j >= nshort]
    size = ver * 4 + 17
    mod = [[False] * size for _ in range(size)]; fn = [[False] * size for _ in range(size)]
    def setf(x, y, d): mod[y][x] = d; fn[y][x] = True
    for i in range(size): setf(6, i, i % 2 == 0); setf(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size: setf(x, y, max(abs(dx), abs(dy)) not in (2, 4))
    if ver > 1:
        na = ver // 7 + 2; step = (ver * 8 + na * 3 + 5) // (na * 4 - 4) * 2
        pos = [6] + sorted(size - 7 - i * step for i in range(na - 1))
        for i, a in enumerate(pos):
            for j, b in enumerate(pos):
                if (i == 0 and j == 0) or (i == 0 and j == na - 1) or (i == na - 1 and j == 0): continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3): setf(a + dx, b + dy, max(abs(dx), abs(dy)) != 1)
    def fmt(mask):
        d = (0 << 3) | mask; r = d                       # ECC level M = 0b00
        for _ in range(10): r = (r << 1) ^ ((r >> 9) * 0x537)
        b = ((d << 10) | r) ^ 0x5412; g = lambda i: (b >> i) & 1 == 1
        for i in range(6): setf(8, i, g(i))
        setf(8, 7, g(6)); setf(8, 8, g(7)); setf(7, 8, g(8))
        for i in range(9, 15): setf(14 - i, 8, g(i))
        for i in range(8): setf(size - 1 - i, 8, g(i))
        for i in range(8, 15): setf(8, size - 15 + i, g(i))
        setf(8, size - 8, True)
    fmt(0)
    if ver >= 7:
        r = ver
        for _ in range(12): r = (r << 1) ^ ((r >> 11) * 0x1F25)
        b = (ver << 12) | r
        for i in range(18):
            d = (b >> i) & 1 == 1; a, c = size - 11 + i % 3, i // 3
            setf(a, c, d); setf(c, a, d)
    i = 0; right = size - 1
    while right >= 1:
        if right == 6: right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j; up = ((right + 1) & 2) == 0; y = size - 1 - vert if up else vert
                if not fn[y][x] and i < len(allcw) * 8:
                    mod[y][x] = (allcw[i >> 3] >> (7 - (i & 7))) & 1 == 1; i += 1
        right -= 2
    masks = [lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0, lambda x, y: (x + y) % 3 == 0,
             lambda x, y: (x // 3 + y // 2) % 2 == 0, lambda x, y: x * y % 2 + x * y % 3 == 0,
             lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0, lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0]
    def apply(m):
        for y in range(size):
            for x in range(size):
                if not fn[y][x] and masks[m](x, y): mod[y][x] = not mod[y][x]
    def penalty():
        p = 0
        for rows in (mod, [list(c) for c in zip(*mod)]):
            for row in rows:
                run, prev = 0, None
                for v in row:
                    if v == prev: run += 1
                    else:
                        if run >= 5: p += run - 2
                        run, prev = 1, v
                if run >= 5: p += run - 2
        for y in range(size - 1):
            for x in range(size - 1):
                if mod[y][x] == mod[y][x + 1] == mod[y + 1][x] == mod[y + 1][x + 1]: p += 3
        dark = sum(v for row in mod for v in row); total = size * size
        p += (abs(dark * 20 - total * 10) + total - 1) // total * 10
        return p
    best = None
    for m in range(8):
        apply(m); fmt(m); pen = penalty()
        if best is None or pen < best[0]: best = (pen, m)
        apply(m)                                          # undo (XOR)
    apply(best[1]); fmt(best[1])
    return mod

def qr_svg(text, scale=6, border=4):
    m = qr_matrix(text); n = len(m) + border * 2
    path = "".join("M%d,%dh1v1h-1z" % (x + border, y + border) for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" shape-rendering="crispEdges" role="img" aria-label="QR code">'
            '<rect width="100%%" height="100%%" fill="#fff"/><path d="%s" fill="#000"/></svg>') % (n, n, n * scale, n * scale, path)

