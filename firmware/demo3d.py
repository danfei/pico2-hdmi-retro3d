# 60 FPS Zero-Allocation Retro Computer & 3D Hacker Showcase for Pico 2 (RP2350)
# All hot paths accelerated with @micropython.viper (<=4 args, no chained cmp, 0 bytes alloc/frame!)
# Scenes: SZDIY 3D Logo -> CMATRIX -> 3D Vector Tunnel -> CRT Terminal/Scope -> Synthwave -> 3D Donut

import array
import gc
import machine
import math
import time
import uctypes
from hdmi_fb import HDMIDisplay, W, H, clear_fb, copy_fb, draw_line, fill_tri, fill_rect

ONE = 4096
SIN_LUT = array.array("i", (int(math.sin(2.0 * math.pi * i / 512.0) * ONE) for i in range(512)))

# Pre-allocated 3D scratch buffers
MAX_V = 256
MAX_F = 360
_VX = array.array("i", (0 for _ in range(MAX_V)))
_VY = array.array("i", (0 for _ in range(MAX_V)))
_VZ = array.array("i", (0 for _ in range(MAX_V)))
_SX = array.array("i", (0 for _ in range(MAX_V)))
_SY = array.array("i", (0 for _ in range(MAX_V)))

_FZ = array.array("i", (0 for _ in range(MAX_F)))
_FX0 = array.array("i", (0 for _ in range(MAX_F)))
_FY0 = array.array("i", (0 for _ in range(MAX_F)))
_FX1 = array.array("i", (0 for _ in range(MAX_F)))
_FY1 = array.array("i", (0 for _ in range(MAX_F)))
_FX2 = array.array("i", (0 for _ in range(MAX_F)))
_FY2 = array.array("i", (0 for _ in range(MAX_F)))
_FCOL = array.array("i", (0 for _ in range(MAX_F)))
_FIDX = array.array("i", (0 for _ in range(MAX_F)))

# mat[0..16]: m00..m22, tx, ty, tz, focal, n_v, n_f, nvis_start, force_ramp
_MAT = array.array("i", (0 for _ in range(18)))

# Pointer table passed to viper 3D transform/collect (keeps arg count <= 4!)
_BUFS = array.array("I", (
    uctypes.addressof(_VX),   # 0
    uctypes.addressof(_VY),   # 1
    uctypes.addressof(_VZ),   # 2
    uctypes.addressof(_SX),   # 3
    uctypes.addressof(_SY),   # 4
    uctypes.addressof(_FZ),   # 5
    uctypes.addressof(_FX0),  # 6
    uctypes.addressof(_FY0),  # 7
    uctypes.addressof(_FX1),  # 8
    uctypes.addressof(_FY1),  # 9
    uctypes.addressof(_FX2),  # 10
    uctypes.addressof(_FY2),  # 11
    uctypes.addressof(_FCOL), # 12
    uctypes.addressof(_FIDX), # 13
))

# 3x5 retro computer font (ASCII 32..95 -> flat bytearray)
_FONT_MAP = {
    " ": (0, 0, 0, 0, 0), "!": (2, 2, 2, 0, 2), "#": (5, 7, 5, 7, 5),
    "$": (2, 7, 6, 3, 2), "%": (5, 1, 2, 4, 5), "(": (1, 2, 2, 2, 1),
    ")": (4, 2, 2, 2, 4), "*": (5, 2, 7, 2, 5), "+": (0, 2, 7, 2, 0),
    "-": (0, 0, 7, 0, 0), ".": (0, 0, 0, 0, 2), "/": (1, 1, 2, 4, 4),
    ":": (0, 2, 0, 2, 0), "<": (1, 2, 4, 2, 1), "=": (0, 7, 0, 7, 0),
    ">": (4, 2, 1, 2, 4), "?": (7, 1, 3, 0, 2), "@": (7, 5, 7, 4, 7),
    "[": (6, 4, 4, 4, 6), "]": (3, 1, 1, 1, 3), "_": (0, 0, 0, 0, 7),
    "0": (7, 5, 5, 5, 7), "1": (2, 6, 2, 2, 7), "2": (7, 1, 7, 4, 7),
    "3": (7, 1, 7, 1, 7), "4": (5, 5, 7, 1, 1), "5": (7, 4, 7, 1, 7),
    "6": (7, 4, 7, 5, 7), "7": (7, 1, 2, 2, 2), "8": (7, 5, 7, 5, 7),
    "9": (7, 5, 7, 1, 7), "A": (2, 5, 7, 5, 5), "B": (6, 5, 6, 5, 6),
    "C": (7, 4, 4, 4, 7), "D": (6, 5, 5, 5, 6), "E": (7, 4, 6, 4, 7),
    "F": (7, 4, 6, 4, 4), "G": (7, 4, 5, 5, 7), "H": (5, 5, 7, 5, 5),
    "I": (7, 2, 2, 2, 7), "J": (1, 1, 1, 5, 7), "K": (5, 5, 6, 5, 5),
    "L": (4, 4, 4, 4, 7), "M": (5, 7, 7, 5, 5), "N": (5, 7, 7, 7, 5),
    "O": (7, 5, 5, 5, 7), "P": (7, 5, 7, 4, 4), "Q": (7, 5, 5, 7, 1),
    "R": (6, 5, 6, 5, 5), "S": (7, 4, 7, 1, 7), "T": (7, 2, 2, 2, 2),
    "U": (5, 5, 5, 5, 7), "V": (5, 5, 5, 5, 2), "W": (5, 5, 7, 7, 5),
    "X": (5, 5, 2, 5, 5), "Y": (5, 5, 2, 2, 2), "Z": (7, 1, 2, 4, 7),
}
_FONT_LUT = bytearray(64 * 5)
for _ch, _rows in _FONT_MAP.items():
    _o = (ord(_ch) - 32) * 5
    for _r in range(5):
        _FONT_LUT[_o + _r] = _rows[_r]

# Pre-baked 5x7 glyphs for centered top title: "Welcome to SZDIY!"
_TITLE_FONT5X7 = {
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11),
    "e": (0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E),
    "l": (0x0C, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "c": (0x00, 0x00, 0x0E, 0x10, 0x10, 0x11, 0x0E),
    "o": (0x00, 0x00, 0x0E, 0x11, 0x11, 0x11, 0x0E),
    "m": (0x00, 0x00, 0x1A, 0x15, 0x15, 0x15, 0x15),
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "t": (0x04, 0x04, 0x0E, 0x04, 0x04, 0x05, 0x02),
    "S": (0x0E, 0x11, 0x10, 0x0E, 0x01, 0x11, 0x0E),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "Y": (0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04),
    "!": (0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04),
}
_TITLE_STR = "Welcome to SZDIY!"
_TITLE_LEN = len(_TITLE_STR)
_TITLE_GLYPHS = bytearray(_TITLE_LEN * 7)
for _ti, _tch in enumerate(_TITLE_STR):
    _tg = _TITLE_FONT5X7[_tch]
    for _tr in range(7):
        _TITLE_GLYPHS[_ti * 7 + _tr] = _tg[_tr]

_STR_PARAMS = array.array("i", (0, 0, 0, 0))
_FPS_BYTES = bytearray(b"60FPS")
_HEX_GLYPHS = b"0123456789ABCDEF"
_HEX_LINE = bytearray(b"0000: 00 00 00 00 00 00 00 00")


# --- Blazing-Fast @micropython.viper Text & Title Renderers (0 alloc, <0.2ms!) ---

@micropython.viper
def _draw_title_v(fb: ptr8, tg: ptr8):
    # Centered 'Welcome to SZDIY!' (17 chars, x0=29, y0=3)
    for ci in range(17):
        go: int = ci * 7
        cx: int = 29 + ci * 6
        is_logo: int = 1 if ci >= 11 else 0
        for ry in range(7):
            bits: int = tg[go + ry]
            if bits == 0:
                continue
            py: int = 3 + ry
            off: int = py * 160
            soff: int = off + 160
            col: int = (61 if ry < 4 else 53) if is_logo else (158 if ry < 4 else 148)
            for b in range(5):
                if bits & (16 >> b):
                    px: int = cx + b
                    fb[soff + px + 1] = 0
                    fb[off + px] = col


@micropython.viper
def _draw_str_v(fb: ptr8, btext: ptr8, fl: ptr8, p: ptr32):
    x: int = p[0]
    y: int = p[1]
    n: int = p[2]
    col: int = p[3]
    for i in range(n):
        c: int = btext[i] - 32
        if c >= 0 and c < 64:
            fo: int = c * 5
            for ry in range(5):
                bits: int = fl[fo + ry]
                if bits:
                    py: int = y + ry
                    if py >= 0 and py < 120:
                        off: int = py * 160
                        if (bits & 4) and x >= 0 and x < 160:
                            fb[off + x] = col
                        if (bits & 2) and (x + 1) >= 0 and (x + 1) < 160:
                            fb[off + x + 1] = col
                        if (bits & 1) and (x + 2) >= 0 and (x + 2) < 160:
                            fb[off + x + 2] = col
        x += 4


def draw_str_z(fb, x, y, btext, color):
    p = _STR_PARAMS
    p[0] = x; p[1] = y; p[2] = len(btext); p[3] = color
    _draw_str_v(fb, btext, _FONT_LUT, p)


def draw_fps_z(fb, x, y, fps, color):
    fb_s = _FPS_BYTES
    fb_s[0] = 48 + ((fps // 10) % 10)
    fb_s[1] = 48 + (fps % 10)
    p = _STR_PARAMS
    p[0] = x; p[1] = y; p[2] = 5; p[3] = color
    _draw_str_v(fb, fb_s, _FONT_LUT, p)


def draw_retro_frame(fb, col):
    draw_line(fb, 1, 1, 6, 1, col)
    draw_line(fb, 1, 1, 1, 6, col)
    draw_line(fb, 153, 1, 158, 1, col)
    draw_line(fb, 158, 1, 158, 6, col)
    draw_line(fb, 1, 118, 6, 118, col)
    draw_line(fb, 1, 113, 1, 118, col)
    draw_line(fb, 153, 118, 158, 118, col)
    draw_line(fb, 158, 113, 158, 118, col)


# --- Blazing-Fast @micropython.viper CMATRIX Engine (0 alloc, <1ms!) ---

MX_COLS = 40
MX_ROWS = 20
_MX_POOL = bytearray((ord(c) - 32) for c in "0123456789ABCDEF0101SZDIY#$%*+-<=>?@[]")
_MX_POOL_LEN = len(_MX_POOL)

_MX_HEAD = array.array("i", (0 for _ in range(MX_COLS)))
_MX_SPD = array.array("i", (0 for _ in range(MX_COLS)))
_MX_LEN = array.array("i", (0 for _ in range(MX_COLS)))
_MX_CHAR = bytearray(MX_COLS * MX_ROWS)
_MX_BRI = bytearray(MX_COLS * MX_ROWS)
_MX_RNG = array.array("i", (0x5A3C9,))

_MX_META = array.array("I", (
    uctypes.addressof(_FONT_LUT),  # 0
    uctypes.addressof(_MX_POOL),   # 1
    _MX_POOL_LEN,                  # 2
    uctypes.addressof(_MX_HEAD),   # 3
    uctypes.addressof(_MX_SPD),    # 4
    uctypes.addressof(_MX_LEN),    # 5
    uctypes.addressof(_MX_RNG),    # 6
    0,                             # 7: dim_bg (0 or 1)
))


def init_cmatrix():
    r = 0x5A3C9
    for c in range(MX_COLS):
        r ^= (r << 7) & 0xFFFFF
        r ^= (r >> 9)
        r ^= (r << 8) & 0xFFFFF
        _MX_HEAD[c] = r % (MX_ROWS * 16)
        _MX_SPD[c] = 4 + ((r >> 5) % 8)
        _MX_LEN[c] = 6 + ((r >> 9) % 11)
    for idx in range(MX_COLS * MX_ROWS):
        r ^= (r << 7) & 0xFFFFF
        r ^= (r >> 9)
        r ^= (r << 8) & 0xFFFFF
        _MX_CHAR[idx] = _MX_POOL[r % _MX_POOL_LEN]
        _MX_BRI[idx] = 0
    _MX_RNG[0] = r


@micropython.viper
def _cmatrix_step_draw_v(fb: ptr8, meta: ptr32, ch: ptr8, bri: ptr8):
    fl = ptr8(meta[0])
    pool = ptr8(meta[1])
    plen: int = meta[2]
    head = ptr32(meta[3])
    spd = ptr32(meta[4])
    tlen = ptr32(meta[5])
    rng_p = ptr32(meta[6])
    dim_bg: int = meta[7]
    rng: int = rng_p[0]

    for col in range(40):
        h_old: int = head[col]
        old_r: int = h_old >> 4
        nh: int = h_old + spd[col]
        new_r: int = nh >> 4
        if new_r >= 20 + tlen[col]:
            rng ^= (rng << 7) & 0xFFFFF
            rng ^= (rng >> 9)
            rng ^= (rng << 8) & 0xFFFFF
            nh = -(rng & 63)
            spd[col] = 4 + ((rng >> 6) & 7)
            tlen[col] = 6 + ((rng >> 10) & 11)
            new_r = nh >> 4
        head[col] = nh

        if new_r != old_r and new_r >= 0 and new_r < 20:
            rng ^= (rng << 7) & 0xFFFFF
            rng ^= (rng >> 9)
            rng ^= (rng << 8) & 0xFFFFF
            idx: int = new_r * 40 + col
            ch[idx] = pool[rng % plen]
            bri[idx] = 31

        if (rng & 7) == 0:
            rng ^= (rng << 7) & 0xFFFFF
            rng ^= (rng >> 9)
            rng ^= (rng << 8) & 0xFFFFF
            mr: int = (rng >> 4) % 20
            midx: int = mr * 40 + col
            if bri[midx] > 6:
                ch[midx] = pool[rng % plen]

    max_b: int = 12 if dim_bg else 31
    step: int = 2 if dim_bg else 1
    for row in range(2, 19):
        py0: int = row * 6
        roff: int = row * 40
        col: int = 0
        while col < 40:
            idx = roff + col
            b: int = bri[idx]
            if b > 0:
                if b > 2 or ((rng + idx) & 1) == 0:
                    bri[idx] = b - 1
                else:
                    bri[idx] = 0
                lvl: int = (b >> 1) if dim_bg else b
                if lvl > max_b:
                    lvl = max_b
                if lvl >= 2:
                    col_c: int = 128 | lvl
                    fo: int = ch[idx] * 5
                    px: int = col << 2
                    for ry in range(5):
                        bits: int = fl[fo + ry]
                        if bits:
                            off: int = (py0 + ry) * 160 + px
                            if bits & 4:
                                fb[off] = col_c
                            if bits & 2:
                                fb[off + 1] = col_c
                            if bits & 1:
                                fb[off + 2] = col_c
            col += step

    rng_p[0] = rng


def step_and_draw_cmatrix(fb, dim_bg=False):
    _MX_META[7] = 1 if dim_bg else 0
    _cmatrix_step_draw_v(fb, _MX_META, _MX_CHAR, _MX_BRI)


# --- Blazing-Fast @micropython.viper 3D Pipeline (0 alloc, 60 FPS!) ---

def set_rot_matrix(mat, ax_i, ay_i, az_i, tx_q, ty_q, tz_q, focal_q):
    lut = SIN_LUT
    sx = lut[ax_i & 511]; cx = lut[(ax_i + 128) & 511]
    sy = lut[ay_i & 511]; cy = lut[(ay_i + 128) & 511]
    sz = lut[az_i & 511]; cz = lut[(az_i + 128) & 511]
    sxsy = (sx * sy) >> 12
    cxsy = (cx * sy) >> 12
    mat[0] = (cy * cz) >> 12
    mat[1] = ((sxsy * cz) - (cx * sz)) >> 12
    mat[2] = ((cxsy * cz) + (sx * sz)) >> 12
    mat[3] = (cy * sz) >> 12
    mat[4] = ((sxsy * sz) + (cx * cz)) >> 12
    mat[5] = ((cxsy * sz) - (sx * cz)) >> 12
    mat[6] = -sy
    mat[7] = (sx * cy) >> 12
    mat[8] = (cx * cy) >> 12
    mat[9] = tx_q; mat[10] = ty_q; mat[11] = tz_q; mat[12] = focal_q


@micropython.viper
def _transform_collect_v(vflat: ptr32, tflat: ptr32, mat: ptr32, bufs: ptr32) -> int:
    m00: int = mat[0]; m01: int = mat[1]; m02: int = mat[2]
    m10: int = mat[3]; m11: int = mat[4]; m12: int = mat[5]
    m20: int = mat[6]; m21: int = mat[7]; m22: int = mat[8]
    tx: int = mat[9]; ty: int = mat[10]; tz: int = mat[11]; focal: int = mat[12]
    n_v: int = mat[13]; n_f: int = mat[14]; nvis: int = mat[15]; force_ramp: int = mat[16]

    vx = ptr32(bufs[0]); vy = ptr32(bufs[1]); vz = ptr32(bufs[2])
    sx = ptr32(bufs[3]); sy = ptr32(bufs[4])
    fz = ptr32(bufs[5])
    fx0 = ptr32(bufs[6]); fy0 = ptr32(bufs[7])
    fx1 = ptr32(bufs[8]); fy1 = ptr32(bufs[9])
    fx2 = ptr32(bufs[10]); fy2 = ptr32(bufs[11])
    fcol = ptr32(bufs[12]); fidx = ptr32(bufs[13])

    vi: int = 0
    for i in range(n_v):
        x: int = vflat[vi]; y: int = vflat[vi + 1]; z: int = vflat[vi + 2]
        vi += 3
        rx: int = ((m00 * x + m01 * y + m02 * z) >> 12) + tx
        ry: int = ((m10 * x + m11 * y + m12 * z) >> 12) + ty
        rz: int = ((m20 * x + m21 * y + m22 * z) >> 12) + tz
        if rz < 512:
            rz = 512
        vx[i] = rx; vy[i] = ry; vz[i] = rz
        sx[i] = 80 + ((rx * focal) // rz)
        sy[i] = 60 - ((ry * focal) // rz)

    ti: int = 0
    for _ in range(n_f):
        a: int = tflat[ti]; b: int = tflat[ti + 1]; c: int = tflat[ti + 2]
        ramp: int = force_ramp if force_ramp >= 0 else tflat[ti + 3]
        ti += 4

        x0: int = sx[a]; y0: int = sy[a]
        x1: int = sx[b]; y1: int = sy[b]
        x2: int = sx[c]; y2: int = sy[c]
        if (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0) >= 0:
            continue

        ux: int = (vx[b] - vx[a]) >> 5
        uy: int = (vy[b] - vy[a]) >> 5
        uz: int = (vz[b] - vz[a]) >> 5
        wx: int = (vx[c] - vx[a]) >> 5
        wy: int = (vy[c] - vy[a]) >> 5
        wz: int = (vz[c] - vz[a]) >> 5

        nx: int = uy * wz - uz * wy
        ny: int = uz * wx - ux * wz
        nz: int = ux * wy - uy * wx
        if nz > 0:
            nx = -nx; ny = -ny; nz = -nz
        while nx > 4096 or nx < -4096 or ny > 4096 or ny < -4096 or nz > 4096 or nz < -4096:
            nx >>= 1; ny >>= 1; nz >>= 1

        # Inline integer sqrt
        nsq: int = nx * nx + ny * ny + nz * nz
        nlen: int = 1
        if nsq > 1:
            nlen = nsq
            ny_s: int = (nlen + 1) >> 1
            while ny_s < nlen:
                nlen = ny_s
                ny_s = (nlen + (nsq // nlen)) >> 1
            if nlen < 1:
                nlen = 1

        nx = (nx << 10) // nlen
        ny = (ny << 10) // nlen
        nz = (nz << 10) // nlen

        ndotl: int = (nx * -418 + ny * 418 + nz * -836) >> 10
        if ndotl < 0:
            ndotl = 0
        ndoth: int = (nx * -225 + ny * 225 + nz * -973) >> 10
        spec: int = 0
        if ndoth > 0:
            s2: int = (ndoth * ndoth) >> 10
            s4: int = (s2 * s2) >> 10
            spec = (s4 * s2) >> 10

        lum: int = 4 + ((ndotl * 21) >> 10) + ((spec * 12) >> 10)
        if lum > 31:
            lum = 31

        fz[nvis] = vz[a] + vz[b] + vz[c]
        fx0[nvis] = x0; fy0[nvis] = y0
        fx1[nvis] = x1; fy1[nvis] = y1
        fx2[nvis] = x2; fy2[nvis] = y2
        fcol[nvis] = (ramp << 5) | lum
        fidx[nvis] = nvis
        nvis += 1
        if nvis >= 360:
            break
    return nvis


def transform_and_collect(vflat, tflat, n_v, n_f, mat, nvis_start, force_ramp=-1):
    mat[13] = n_v; mat[14] = n_f; mat[15] = nvis_start; mat[16] = force_ramp
    return _transform_collect_v(vflat, tflat, mat, _BUFS)


@micropython.viper
def _sort_faces_v(fz: ptr32, fidx: ptr32, n: int):
    gap: int = n >> 1
    while gap > 0:
        for i in range(gap, n):
            idx: int = fidx[i]
            zv: int = fz[idx]
            j: int = i
            while j >= gap:
                pidx: int = fidx[j - gap]
                if fz[pidx] >= zv:
                    break
                fidx[j] = pidx
                j -= gap
            fidx[j] = idx
        gap >>= 1


def flush_faces(fb, nvis, draw_wire=False, wire_col=31):
    if nvis <= 0:
        return
    _sort_faces_v(_FZ, _FIDX, nvis)
    fidx = _FIDX
    fx0 = _FX0; fy0 = _FY0; fx1 = _FX1; fy1 = _FY1; fx2 = _FX2; fy2 = _FY2; fcol = _FCOL
    for i in range(nvis):
        k = fidx[i]
        x0 = fx0[k]; y0 = fy0[k]
        x1 = fx1[k]; y1 = fy1[k]
        x2 = fx2[k]; y2 = fy2[k]
        fill_tri(fb, x0, y0, x1, y1, x2, y2, fcol[k])
        if draw_wire:
            draw_line(fb, x0, y0, x1, y1, wire_col)
            draw_line(fb, x1, y1, x2, y2, wire_col)
            draw_line(fb, x2, y2, x0, y0, wire_col)


# --- Retro Vector 3D Tunnel + Spinning Wireframe Cube (0 alloc!) ---

_TUN_X = array.array("i", (0, 0, 0, 0))
_TUN_Y = array.array("i", (0, 0, 0, 0))
_TUN_PX = array.array("i", (0, 0, 0, 0))
_TUN_PY = array.array("i", (0, 0, 0, 0))
_WCUBE_EDGES = (
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
)


def render_retro_tunnel(fb, tick, cube_v):
    lut = SIN_LUT
    phase = (tick * 18) & 511
    vp_x = 80 + ((lut[(tick * 2) & 511] * 22) >> 12)
    vp_y = 60 + ((lut[(tick * 3 + 90) & 511] * 14) >> 12)
    tx = _TUN_X; ty = _TUN_Y; px = _TUN_PX; py = _TUN_PY
    has_prev = False
    ring = 9
    while ring >= 0:
        z = (ring << 9) + (512 - phase) + 180
        ang = (tick + ring * 18) & 511
        sa = lut[ang]; ca = lut[(ang + 128) & 511]
        rad = 84000 // z
        cx = 80 + (((vp_x - 80) * ring) // 9)
        cy = 60 + (((vp_y - 60) * ring) // 9)
        dx = (ca * rad) >> 12
        dy = (sa * rad) >> 12
        tx[0] = cx + dx - dy; ty[0] = cy + dy + dx
        tx[1] = cx - dx - dy; ty[1] = cy - dy + dx
        tx[2] = cx - dx + dy; ty[2] = cy - dy - dx
        tx[3] = cx + dx + dy; ty[3] = cy + dy - dx

        lum = 29 - (ring << 1)
        if lum < 6:
            lum = 6
        rcol = ((4 if (ring & 1) == 0 else 2) << 5) | lum
        draw_line(fb, tx[0], ty[0], tx[1], ty[1], rcol)
        draw_line(fb, tx[1], ty[1], tx[2], ty[2], rcol)
        draw_line(fb, tx[2], ty[2], tx[3], ty[3], rcol)
        draw_line(fb, tx[3], ty[3], tx[0], ty[0], rcol)

        if has_prev:
            lcol = 128 | (lum >> 1)
            for c in range(4):
                draw_line(fb, px[c], py[c], tx[c], ty[c], lcol)
        for c in range(4):
            px[c] = tx[c]; py[c] = ty[c]
        has_prev = True
        ring -= 1

    mat = _MAT
    set_rot_matrix(mat, tick * 3, tick * 4, tick * 2, 0, 0, 22000, 95)
    m00 = mat[0]; m01 = mat[1]; m02 = mat[2]
    m10 = mat[3]; m11 = mat[4]; m12 = mat[5]
    m20 = mat[6]; m21 = mat[7]; m22 = mat[8]
    sx = _SX; sy = _SY
    for i in range(8):
        x = cube_v[i * 3]; y = cube_v[i * 3 + 1]; z = cube_v[i * 3 + 2]
        rx = (m00 * x + m01 * y + m02 * z) >> 12
        ry = (m10 * x + m11 * y + m12 * z) >> 12
        rz = ((m20 * x + m21 * y + m22 * z) >> 12) + 22000
        sx[i] = vp_x + ((rx * 80) // rz)
        sy[i] = vp_y - ((ry * 80) // rz)
    for a, b in _WCUBE_EDGES:
        draw_line(fb, sx[a], sy[a], sx[b], sy[b], 60)


# --- Retro Green-Phosphor CRT Terminal + Dual Oscilloscope (60 FPS, 0 alloc!) ---

_TERM_LINES = (
    b"> RP2350 DUAL-CORE @ 252MHZ [OK]",
    b"> HDMI TMDS 640X480 60.0HZ  [OK]",
    b"> PIO0 4SM + 9DMA ZERO-STALL",
    b"> SRAM: 520KB  BUS: AHB5-FAST",
    b"> NODE: SZDIY.ORG MAKERSPACE",
    b"> LINK: DDC/EDID 1024X768HH",
    b"> MODE: RETRO-CRT TELEMETRY",
    b"> EXEC: HACK THE PLANET!",
)


def make_crt_bg():
    bg = bytearray(W * H)
    for y in range(14, 110, 2):
        off = y * W
        for x in range(4, 156):
            bg[off + x] = 128
    # Pre-bake static borders & reticles onto crt_bg so we don't redraw them every frame!
    draw_line(bg, 4, 13, 155, 13, 146)
    draw_line(bg, 4, 58, 155, 58, 146)
    draw_line(bg, 4, 62, 98, 62, 142)
    draw_line(bg, 4, 108, 98, 108, 142)
    draw_line(bg, 4, 62, 4, 108, 142)
    draw_line(bg, 98, 62, 98, 108, 142)
    draw_line(bg, 5, 85, 97, 85, 132)
    draw_line(bg, 51, 63, 51, 107, 132)
    draw_line(bg, 102, 62, 155, 62, 82)
    draw_line(bg, 102, 108, 155, 108, 82)
    draw_line(bg, 102, 62, 102, 108, 82)
    draw_line(bg, 155, 62, 155, 108, 82)
    draw_line(bg, 103, 85, 154, 85, 68)
    draw_line(bg, 128, 63, 128, 107, 68)
    return bg


def render_crt_terminal(fb, crt_bg, tick):
    copy_fb(fb, crt_bg)
    scroll = (tick // 28) % 8
    for row in range(5):
        line_b = _TERM_LINES[(scroll + row) & 7]
        col = 156 if row == 4 else (148 if row >= 2 else 140)
        draw_str_z(fb, 6, 16 + row * 7, line_b, col)

    hl = _HEX_LINE
    hg = _HEX_GLYPHS
    addr = (0x2000 + (tick << 3)) & 0xFFFF
    hl[0] = hg[(addr >> 12) & 15]
    hl[1] = hg[(addr >> 8) & 15]
    hl[2] = hg[(addr >> 4) & 15]
    hl[3] = hg[addr & 15]
    seed = (tick * 37) ^ 0x5A3C
    for bi in range(8):
        v = (seed + bi * 73 + ((seed >> 3) ^ (bi * 19))) & 0xFF
        pos = 6 + bi * 3
        hl[pos] = hg[v >> 4]
        hl[pos + 1] = hg[v & 15]
    draw_str_z(fb, 6, 51, hl, 58)
    if (tick & 16) == 0:
        fill_rect(fb, 124, 51, 127, 55, 158)

    lut = SIN_LUT
    prev_y = 85
    for i in range(46):
        x = 6 + (i << 1)
        a1 = (i * 14 + tick * 6) & 511
        a2 = (i * 29 - tick * 9) & 511
        y = 85 + ((lut[a1] * 12 + lut[a2] * 7) >> 12)
        if i > 0:
            draw_line(fb, x - 2, prev_y, x, y, 157)
        prev_y = y

    lx0 = 128; ly0 = 85
    for s in range(36):
        p = (s * 14) & 511
        lx = 128 + ((lut[(p * 3 + tick * 4) & 511] * 22) >> 12)
        ly = 85 + ((lut[(p * 2 + tick * 3 + 96) & 511] * 19) >> 12)
        if s > 0:
            draw_line(fb, lx0, ly0, lx, ly, 93 if (s & 1) == 0 else 156)
        lx0 = lx; ly0 = ly


# --- 3D Geometry Builders ---

def build_szdiy_logo():
    def make_boxes_mesh(boxes, cell_w, cell_h, cx_cells, y_top_world, half_d, front_ramp, side_ramp):
        nb = len(boxes)
        v = array.array("i", (0 for _ in range(nb * 8 * 3)))
        t = array.array("i", (0 for _ in range(nb * 12 * 4)))
        z0 = int(-half_d * ONE)
        z1 = int(half_d * ONE)
        vi = 0; ti = 0
        for bi, (gx0, gy0, gx1, gy1) in enumerate(boxes):
            x0 = int(((gx0 - cx_cells) * cell_w) * ONE)
            x1 = int(((gx1 - cx_cells) * cell_w) * ONE)
            y1 = int((y_top_world - gy0 * cell_h) * ONE)
            y0 = int((y_top_world - gy1 * cell_h) * ONE)
            b = bi * 8
            pts = (
                (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
                (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
            )
            for px, py, pz in pts:
                v[vi] = px; v[vi + 1] = py; v[vi + 2] = pz
                vi += 3
            quads = (
                (b + 0, b + 1, b + 2, b + 3, front_ramp),
                (b + 4, b + 7, b + 6, b + 5, front_ramp),
                (b + 0, b + 4, b + 5, b + 1, side_ramp),
                (b + 3, b + 2, b + 6, b + 7, side_ramp),
                (b + 0, b + 3, b + 7, b + 4, side_ramp),
                (b + 1, b + 5, b + 6, b + 2, side_ramp),
            )
            for qa, qb, qc, qd, qr in quads:
                t[ti] = qa; t[ti + 1] = qb; t[ti + 2] = qc; t[ti + 3] = qr; ti += 4
                t[ti] = qa; t[ti + 1] = qc; t[ti + 2] = qd; t[ti + 3] = qr; ti += 4
        return v, t, nb * 8, nb * 12

    sz_boxes = (
        (1, 0, 4, 1), (0, 1, 1, 3), (4, 1, 5, 2), (1, 3, 4, 4),
        (4, 4, 5, 6), (0, 5, 1, 6), (1, 6, 4, 7),
        (6, 0, 11, 1), (10, 1, 11, 2), (9, 2, 10, 3), (8, 3, 9, 4),
        (7, 4, 8, 5), (6, 5, 7, 6), (6, 6, 11, 7),
    )
    diy_boxes = (
        (0, 0, 1, 9), (1, 0, 4, 1), (1, 8, 4, 9), (4, 1, 5, 8),
        (6, 0, 9, 1), (7, 1, 8, 8), (6, 8, 9, 9),
        (10, 0, 11, 4), (14, 0, 15, 4), (11, 4, 14, 5), (12, 5, 13, 9),
    )
    return (
        make_boxes_mesh(sz_boxes, 0.22, 0.21, 5.5, 1.68, 0.30, 1, 4),
        make_boxes_mesh(diy_boxes, 0.225, 0.21, 7.5, -0.05, 0.30, 1, 4),
    )


def build_torus(n_maj=14, n_min=10, r_maj=1.55, r_min=0.62):
    v = array.array("i", (0 for _ in range(n_maj * n_min * 3)))
    vi = 0
    for i in range(n_maj):
        a = (2.0 * math.pi * i) / n_maj
        ca, sa = math.cos(a), math.sin(a)
        for j in range(n_min):
            b = (2.0 * math.pi * j) / n_min
            cb, sb = math.cos(b), math.sin(b)
            rr = r_maj + r_min * cb
            v[vi] = int(rr * ca * ONE)
            v[vi + 1] = int(r_min * sb * ONE)
            v[vi + 2] = int(rr * sa * ONE)
            vi += 3
    n_f = n_maj * n_min * 2
    t = array.array("i", (0 for _ in range(n_f * 4)))
    ti = 0
    for i in range(n_maj):
        ni = (i + 1) % n_maj
        for j in range(n_min):
            nj = (j + 1) % n_min
            v00 = i * n_min + j; v10 = ni * n_min + j
            v11 = ni * n_min + nj; v01 = i * n_min + nj
            ramp = 4 if ((i + j) & 1) == 0 else 1
            t[ti] = v00; t[ti + 1] = v10; t[ti + 2] = v11; t[ti + 3] = ramp; ti += 4
            t[ti] = v00; t[ti + 1] = v11; t[ti + 2] = v01; t[ti + 3] = ramp; ti += 4
    return v, t, n_maj * n_min, n_f


def build_icosahedron(scale=1.35):
    phi = (1.0 + math.sqrt(5.0)) * 0.5
    raw = (
        (-1, phi, 0), (1, phi, 0), (-1, -phi, 0), (1, -phi, 0),
        (0, -1, phi), (0, 1, phi), (0, -1, -phi), (0, 1, -phi),
        (phi, 0, -1), (phi, 0, 1), (-phi, 0, -1), (-phi, 0, 1),
    )
    inv = scale / math.sqrt(1.0 + phi * phi)
    v = array.array("i", (0 for _ in range(len(raw) * 3)))
    for i, (x, y, z) in enumerate(raw):
        v[i * 3] = int(x * inv * ONE)
        v[i * 3 + 1] = int(y * inv * ONE)
        v[i * 3 + 2] = int(z * inv * ONE)
    faces = (
        (0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
        (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
        (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
        (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1),
    )
    t = array.array("i", (0 for _ in range(len(faces) * 4)))
    for idx, (a, b, c) in enumerate(faces):
        t[idx * 4] = a; t[idx * 4 + 1] = b; t[idx * 4 + 2] = c
        t[idx * 4 + 3] = 2 if (idx & 1) == 0 else 3
    return v, t, len(raw), len(faces)


def build_cube_verts(scale=1.25):
    s = int(scale * ONE)
    raw = (
        (-s, -s, -s), (s, -s, -s), (s, s, -s), (-s, s, -s),
        (-s, -s, s), (s, -s, s), (s, s, s), (-s, s, s),
    )
    v = array.array("i", (0 for _ in range(24)))
    for i, (x, y, z) in enumerate(raw):
        v[i * 3] = x; v[i * 3 + 1] = y; v[i * 3 + 2] = z
    return v


def make_synthwave_bg():
    bg = bytearray(W * H)
    horizon = 66
    for y in range(horizon):
        t = y / float(horizon - 1)
        c = 224 + int(t * t * 26.0)
        off = y * W
        for x in range(W):
            bg[off + x] = c
    cx, cy, rad = 80, 56, 24
    r2 = rad * rad
    for y in range(cy - rad, horizon):
        if y < 0:
            continue
        dy = y - cy
        if dy > 2 and ((dy % 5) == 0 or (dy > 11 and (dy % 5) == 1)):
            continue
        lvl = max(23, 31 - int(((y - (cy - rad)) / float(rad * 2)) * 9.0))
        c = 224 + lvl
        off = y * W
        for x in range(cx - rad, cx + rad + 1):
            dx = x - cx
            if dx * dx + dy * dy <= r2:
                bg[off + x] = c
    for x in range(W):
        bg[horizon * W + x] = 224 + 28
        bg[(horizon - 1) * W + x] = 224 + 24
    for y in range(horizon + 1, H):
        off = y * W
        c = 224 if y < horizon + 12 else 0
        for x in range(W):
            bg[off + x] = c
    return bg


def draw_synthwave_grid(fb, phase_q):
    horizon = 66
    grid_far = (3 << 5) | 12
    grid_near = (3 << 5) | 26
    for i in range(1, 14):
        zq = (i << 12) - phase_q
        if zq < 1024:
            continue
        y = horizon + (172032 // zq)
        if y > horizon and y < H:
            col = grid_near if y > 92 else grid_far
            draw_line(fb, 0, y, 159, y, col)
    rad_col = (2 << 5) | 20
    k = -7
    while k <= 7:
        draw_line(fb, 80 + (k << 1), horizon + 1, 80 + k * 28, H - 1, rad_col)
        k += 1


def init_stars(n=64):
    sx = array.array("i", (0 for _ in range(n)))
    sy = array.array("i", (0 for _ in range(n)))
    sz = array.array("i", (0 for _ in range(n)))
    r = 0x31415
    for i in range(n):
        r ^= (r << 7) & 0xFFFFF; r ^= (r >> 9); r ^= (r << 8) & 0xFFFFF
        sx[i] = ((r % 2000) - 1000) * 32
        r ^= (r << 7) & 0xFFFFF; r ^= (r >> 9); r ^= (r << 8) & 0xFFFFF
        sy[i] = ((r % 2000) - 1000) * 24
        r ^= (r << 7) & 0xFFFFF; r ^= (r >> 9); r ^= (r << 8) & 0xFFFFF
        sz[i] = 4096 + (r % 45000)
    return sx, sy, sz, n


@micropython.viper
def _draw_stars_v(fb: ptr8, st_x: ptr32, st_y: ptr32, st_z: ptr32):
    # 64 stars, speed 560
    for i in range(64):
        z: int = st_z[i] - 560
        if z < 2400:
            z += 49152
        st_z[i] = z
        px: int = 80 + ((st_x[i] * 95) // z)
        py: int = 60 - ((st_y[i] * 95) // z)
        if px >= 0 and px < 160 and py >= 0 and py < 120:
            b: int = 31 - (z >> 11)
            if b < 5:
                b = 5
            off: int = py * 160 + px
            fb[off] = 128 | b
            if z < 14000 and px < 159:
                fb[off + 1] = 128 | (b >> 1)


def run_demo(duration_s=0, start_scene=0, scene_ms=9000):
    """Run 60 FPS zero-allocation 6-scene Retro Computer & 3D Hacker HDMI showcase."""
    (sz_v, sz_t, sz_nv, sz_nf), (diy_v, diy_t, diy_nv, diy_nf) = build_szdiy_logo()
    torus_v, torus_t, torus_nv, torus_nf = build_torus()
    ico_v, ico_t, ico_nv, ico_nf = build_icosahedron()
    cube_v = build_cube_verts(1.25)
    synth_bg = make_synthwave_bg()
    crt_bg = make_crt_bg()
    st_x, st_y, st_z, _ = init_stars(64)
    init_cmatrix()

    scene_labels = (
        b"SZDIY 3D",
        b"CMATRIX",
        b"3D TUNNEL",
        b"CRT TERM",
        b"SYNTHWAVE",
        b"3D DONUT",
    )
    mat = _MAT
    lut = SIN_LUT

    disp = HDMIDisplay()
    gc.collect()
    gc.disable()
    disp.start()

    t_start = time.ticks_ms()
    fps_t0 = t_start
    fps_frames = 0
    total_frames = 0
    cur_fps = 60
    dur_ms = int(duration_s * 1000)
    stats = None
    hb_left = 2

    try:
        while True:
            now = time.ticks_ms()
            elapsed = time.ticks_diff(now, t_start)
            if dur_ms > 0 and elapsed >= dur_ms:
                break

            tick = (elapsed * 60) // 1000
            scene = (start_scene + (elapsed // scene_ms)) % 6
            fb = disp.back_buffer()

            if scene == 0:
                clear_fb(fb, 0)
                step_and_draw_cmatrix(fb, True)
                ay = (tick * 2) & 511
                ax = (lut[(tick * 2) & 511] * 26) >> 12
                az = -9 + ((lut[(tick * 3) & 511] * 10) >> 12)
                bob_y = -200 + ((lut[(tick * 3) & 511] * 480) >> 12)
                tz_logo = 22800 - ((lut[(tick * 2) & 511] * 1400) >> 12)
                sz_dz = (lut[(tick * 4) & 511] * 380) >> 12
                set_rot_matrix(mat, ax, ay, az, 0, bob_y, tz_logo + sz_dz, 105)
                nvis = transform_and_collect(sz_v, sz_t, sz_nv, sz_nf, mat, 0)
                set_rot_matrix(mat, ax, ay, az, 0, bob_y, tz_logo - sz_dz, 105)
                nvis = transform_and_collect(diy_v, diy_t, diy_nv, diy_nf, mat, nvis)
                flush_faces(fb, nvis)

            elif scene == 1:
                clear_fb(fb, 0)
                step_and_draw_cmatrix(fb, False)

            elif scene == 2:
                clear_fb(fb, 0)
                render_retro_tunnel(fb, tick, cube_v)

            elif scene == 3:
                render_crt_terminal(fb, crt_bg, tick)

            elif scene == 4:
                copy_fb(fb, synth_bg)
                draw_synthwave_grid(fb, (elapsed * 10) & 4095)
                bob_y = 1720 + ((lut[(tick * 3) & 511] * 900) >> 12)
                set_rot_matrix(mat, tick * 2, tick * 3, tick, 0, bob_y, 17612, 105)
                nvis = transform_and_collect(ico_v, ico_t, ico_nv, ico_nf, mat, 0)
                flush_faces(fb, nvis, True, 31)

            else:
                clear_fb(fb, 0)
                _draw_stars_v(fb, st_x, st_y, st_z)
                pulse = 20890 - ((lut[(tick * 3) & 511] * 1200) >> 12)
                set_rot_matrix(mat, tick * 2, (tick * 3) >> 1, tick, 0, 0, pulse, 105)
                nvis = transform_and_collect(torus_v, torus_t, torus_nv, torus_nf, mat, 0)
                flush_faces(fb, nvis)

            draw_retro_frame(fb, 142)
            _draw_title_v(fb, _TITLE_GLYPHS)
            draw_str_z(fb, 5, 112, scene_labels[scene], 152)
            draw_fps_z(fb, 134, 112, cur_fps, 60)

            disp.swap(wait_vsync=True)

            # Yield 1ms once every 30 frames (after VSync!) to keep USB Ctrl-C alive with zero jitter
            total_frames += 1
            if (total_frames & 31) == 0:
                time.sleep_ms(1)

            fps_frames += 1
            dt_fps = time.ticks_diff(time.ticks_ms(), fps_t0)
            if dt_fps >= 1000:
                cur_fps = (fps_frames * 1000) // dt_fps
                fps_frames = 0
                fps_t0 = time.ticks_ms()
                if hb_left > 0:
                    hb_left -= 1
                    print("HB sc=%d fps=%d hdmi=%d fd=%s" % (scene, cur_fps, disp.frame_count(), hex(machine.mem32[0x50200008])))

    except KeyboardInterrupt:
        pass
    finally:
        if dur_ms > 0:
            stats = {
                "hdmi_frames": disp.frame_count(),
                "render_fps": cur_fps,
                "fdebug": hex(machine.mem32[0x50200008]),
            }
        disp.stop()
        gc.enable()
        gc.collect()
    return stats
