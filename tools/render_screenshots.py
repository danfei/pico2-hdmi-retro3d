"""
Pixel-exact 640x480 screenshot & animated GIF renderer for pico2-hdmi-retro3d.
Executes the exact firmware/demo3d.py scene geometry, fonts, and palette math
on CPython so README visuals match the live Pico 2 HDMI output 1:1.
"""

import array
import builtins
import os
import sys
import types
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW_DIR = os.path.join(ROOT, "firmware")
OUT_DIR = os.path.join(ROOT, "docs", "images")
os.makedirs(OUT_DIR, exist_ok=True)

W, H = 160, 120


# --- Exact 256-color palette matching firmware/hdmi_fb.py (quantized to DVI 1.0 zero-disp levels) ---
def build_exact_palette():
    exact_levels = []
    for d in range(256):
        n1 = bin(d).count("1")
        qm0 = d & 1
        prev = qm0
        qm = qm0
        if n1 > 4 or (n1 == 4 and qm0 == 0):
            for i in range(1, 8):
                prev = 1 ^ (prev ^ ((d >> i) & 1))
                qm |= prev << i
            q8 = 0
        else:
            for i in range(1, 8):
                prev = prev ^ ((d >> i) & 1)
                qm |= prev << i
            q8 = 1
        if bin(qm).count("1") == 4:
            q9 = 1 - q8
            q_low = qm if q8 else ((~qm) & 0xFF)
            sym = q_low | (q8 << 8) | (q9 << 9)
            tr = sum(1 for b in range(1, 10) if ((sym >> b) & 1) != ((sym >> (b - 1)) & 1))
            if tr <= 5:
                exact_levels.append(d)

    def q(v):
        v = min(255, max(0, v))
        return min(exact_levels, key=lambda k: abs(k - v))

    ramps = (
        (210, 220, 240),  # 0: Silver/White
        (250, 232,  24),  # 1: SZDIY Neon Yellow / Gold
        ( 20, 235, 255),  # 2: Cyber Cyan
        (255,  40, 220),  # 3: Neon Magenta
        ( 35, 240, 110),  # 4: Emerald / Neon Lime
        (255,  45,  60),  # 5: Ruby Red
        ( 60, 120, 255),  # 6: Sapphire Blue
    )
    pal = [(0, 0, 0)] * 256
    for r_idx in range(7):
        br, bg, bb = ramps[r_idx]
        for lvl in range(32):
            idx = (r_idx << 5) | lvl
            if r_idx == 0 and lvl == 0:
                rr, gg, bb_ = 0, 0, 0
            elif lvl < 24:
                t = (lvl + 1) / 24.0
                rr, gg, bb_ = int(br * t), int(bg * t), int(bb * t)
            else:
                s = (lvl - 23) / 8.0
                rr = int(br + (255 - br) * s)
                gg = int(bg + (255 - bg) * s)
                bb_ = int(bb + (255 - bb) * s)
            # Visually dark black (level 8 on HDMI looks pitch black on monitor)
            if idx == 0:
                pal[idx] = (6, 8, 10)
            else:
                pal[idx] = (q(rr), q(gg), q(bb_))

    stops = (
        (0,  (  6,   4,  22)),
        (8,  ( 26,   8,  64)),
        (16, ( 95,  14, 118)),
        (22, (210,  35, 120)),
        (27, (255, 125,  30)),
        (31, (255, 245, 140)),
    )
    for lvl in range(32):
        idx = (7 << 5) | lvl
        for si in range(len(stops) - 1):
            k0, c0 = stops[si]
            k1, c1 = stops[si + 1]
            if k0 <= lvl <= k1:
                t = (lvl - k0) / float(k1 - k0) if k1 > k0 else 0.0
                rr = int(c0[0] + (c1[0] - c0[0]) * t)
                gg = int(c0[1] + (c1[1] - c0[1]) * t)
                bb_ = int(c0[2] + (c1[2] - c0[2]) * t)
                pal[idx] = (q(rr), q(gg), q(bb_))
                break
    return pal


# --- Lightweight CPython shims so firmware/demo3d.py imports & runs verbatim ---
_PTR_REGISTRY = {}
_NEXT_PTR_ID = 100000


def _addressof(obj):
    global _NEXT_PTR_ID
    oid = id(obj)
    for k, v in _PTR_REGISTRY.items():
        if id(v) == oid:
            return k
    _NEXT_PTR_ID += 4
    _PTR_REGISTRY[_NEXT_PTR_ID] = obj
    return _NEXT_PTR_ID


def _deref(ptr_or_obj):
    if isinstance(ptr_or_obj, int):
        return _PTR_REGISTRY[ptr_or_obj]
    return ptr_or_obj


builtins.ptr8 = _deref
builtins.ptr32 = _deref

mp_mod = types.ModuleType("micropython")
mp_mod.viper = lambda fn: fn
mp_mod.native = lambda fn: fn
mp_mod.asm_thumb = lambda fn: fn
sys.modules["micropython"] = mp_mod
builtins.micropython = mp_mod

uc_mod = types.ModuleType("uctypes")
uc_mod.addressof = _addressof
sys.modules["uctypes"] = uc_mod

mach_mod = types.ModuleType("machine")
mach_mod.mem32 = {}
sys.modules["machine"] = mach_mod

hfb_mod = types.ModuleType("hdmi_fb")
hfb_mod.W = W
hfb_mod.H = H
hfb_mod.HDMIDisplay = object


def clear_fb(fb, color):
    fb[:] = bytes([color & 0xFF]) * (W * H)


def copy_fb(dst, src):
    dst[:] = src


def fill_rect(fb, x0, y0, x1, y1, color):
    x0 = max(0, x0); y0 = max(0, y0)
    x1 = min(159, x1); y1 = min(119, y1)
    c = color & 0xFF
    for y in range(y0, y1 + 1):
        off = y * W
        for x in range(x0, x1 + 1):
            fb[off + x] = c


def draw_line(fb, x0, y0, x1, y1, color):
    c = color & 0xFF
    dx = abs(x1 - x0); sx = 1 if x0 < x1 else -1
    dy = abs(y1 - y0); sy = 1 if y0 < y1 else -1
    err = dx - dy
    while True:
        if 0 <= x0 < W and 0 <= y0 < H:
            fb[y0 * W + x0] = c
        if x0 == x1 and y0 == y1:
            break
        e2 = err << 1
        if e2 > -dy:
            err -= dy; x0 += sx
        if e2 < dx:
            err += dx; y0 += sy


def fill_tri(fb, x0, y0, x1, y1, x2, y2, color):
    if y0 > y1:
        y0, y1 = y1, y0; x0, x1 = x1, x0
    if y1 > y2:
        y1, y2 = y2, y1; x1, x2 = x2, x1
    if y0 > y1:
        y0, y1 = y1, y0; x0, x1 = x1, x0
    if y2 < 0 or y0 >= H or y0 == y2:
        return
    c = color & 0xFF
    dx02 = ((x2 - x0) << 16) // (y2 - y0)
    if y1 > y0:
        dx01 = ((x1 - x0) << 16) // (y1 - y0)
        xa = x0 << 16; xb = x0 << 16
        ya, yb = y0, y1
        if ya < 0:
            xa += dx02 * (-ya); xb += dx01 * (-ya); ya = 0
        yb = min(H, yb)
        for y in range(ya, yb):
            xl, xr = xa >> 16, xb >> 16
            if xl > xr: xl, xr = xr, xl
            xl = max(0, xl); xr = min(W - 1, xr)
            if xl <= xr:
                off = y * W
                for x in range(xl, xr + 1):
                    fb[off + x] = c
            xa += dx02; xb += dx01
    if y2 > y1:
        dx12 = ((x2 - x1) << 16) // (y2 - y1)
        xa = (x0 << 16) + dx02 * (y1 - y0)
        xb = x1 << 16
        ya, yb = y1, y2 + 1
        if ya < 0:
            xa += dx02 * (-ya); xb += dx12 * (-ya); ya = 0
        yb = min(H, yb)
        for y in range(ya, yb):
            xl, xr = xa >> 16, xb >> 16
            if xl > xr: xl, xr = xr, xl
            xl = max(0, xl); xr = min(W - 1, xr)
            if xl <= xr:
                off = y * W
                for x in range(xl, xr + 1):
                    fb[off + x] = c
            xa += dx02; xb += dx12


hfb_mod.clear_fb = clear_fb
hfb_mod.copy_fb = copy_fb
hfb_mod.fill_rect = fill_rect
hfb_mod.draw_line = draw_line
hfb_mod.fill_tri = fill_tri
sys.modules["hdmi_fb"] = hfb_mod

sys.path.insert(0, FW_DIR)
import demo3d  # noqa: E402


def fb_to_image(fb, palette, scale=4):
    img = Image.new("RGB", (W, H))
    img.putdata([palette[b] for b in fb])
    return img.resize((W * scale, H * scale), Image.NEAREST)


def main():
    pal = build_exact_palette()
    fb = bytearray(W * H)

    (sz_v, sz_t, sz_nv, sz_nf), (diy_v, diy_t, diy_nv, diy_nf) = demo3d.build_szdiy_logo()
    torus_v, torus_t, torus_nv, torus_nf = demo3d.build_torus()
    ico_v, ico_t, ico_nv, ico_nf = demo3d.build_icosahedron()
    cube_v = demo3d.build_cube_verts(1.25)
    synth_bg = demo3d.make_synthwave_bg()
    crt_bg = demo3d.make_crt_bg()
    st_x, st_y, st_z, _ = demo3d.init_stars(64)
    demo3d.init_cmatrix()
    mat = demo3d._MAT
    lut = demo3d.SIN_LUT

    scene_labels = (
        b"SZDIY 3D", b"CMATRIX", b"3D TUNNEL", b"CRT TERM", b"SYNTHWAVE", b"3D DONUT",
    )

    # Pre-warm matrix rain & stars so screenshots look lush and active
    for _ in range(45):
        demo3d.step_and_draw_cmatrix(fb, False)
        demo3d._draw_stars_v(fb, st_x, st_y, st_z)

    def render_scene(scene, tick, elapsed):
        if scene == 0:
            clear_fb(fb, 0)
            demo3d.step_and_draw_cmatrix(fb, True)
            ay = (tick * 2) & 511
            ax = (lut[(tick * 2) & 511] * 26) >> 12
            az = -9 + ((lut[(tick * 3) & 511] * 10) >> 12)
            bob_y = -200 + ((lut[(tick * 3) & 511] * 480) >> 12)
            tz_logo = 22800 - ((lut[(tick * 2) & 511] * 1400) >> 12)
            sz_dz = (lut[(tick * 4) & 511] * 380) >> 12
            demo3d.set_rot_matrix(mat, ax, ay, az, 0, bob_y, tz_logo + sz_dz, 105)
            nvis = demo3d.transform_and_collect(sz_v, sz_t, sz_nv, sz_nf, mat, 0)
            demo3d.set_rot_matrix(mat, ax, ay, az, 0, bob_y, tz_logo - sz_dz, 105)
            nvis = demo3d.transform_and_collect(diy_v, diy_t, diy_nv, diy_nf, mat, nvis)
            demo3d.flush_faces(fb, nvis)
        elif scene == 1:
            clear_fb(fb, 0)
            demo3d.step_and_draw_cmatrix(fb, False)
        elif scene == 2:
            clear_fb(fb, 0)
            demo3d.render_retro_tunnel(fb, tick, cube_v)
        elif scene == 3:
            demo3d.render_crt_terminal(fb, crt_bg, tick)
        elif scene == 4:
            copy_fb(fb, synth_bg)
            demo3d.draw_synthwave_grid(fb, (elapsed * 10) & 4095)
            bob_y = 1720 + ((lut[(tick * 3) & 511] * 900) >> 12)
            demo3d.set_rot_matrix(mat, tick * 2, tick * 3, tick, 0, bob_y, 17612, 105)
            nvis = demo3d.transform_and_collect(ico_v, ico_t, ico_nv, ico_nf, mat, 0)
            demo3d.flush_faces(fb, nvis, True, 31)
        else:
            clear_fb(fb, 0)
            demo3d._draw_stars_v(fb, st_x, st_y, st_z)
            pulse = 20890 - ((lut[(tick * 3) & 511] * 1200) >> 12)
            demo3d.set_rot_matrix(mat, tick * 2, (tick * 3) >> 1, tick, 0, 0, pulse, 105)
            nvis = demo3d.transform_and_collect(torus_v, torus_t, torus_nv, torus_nf, mat, 0)
            demo3d.flush_faces(fb, nvis)

        demo3d.draw_retro_frame(fb, 142)
        demo3d._draw_title_v(fb, demo3d._TITLE_GLYPHS)
        demo3d.draw_str_z(fb, 5, 112, scene_labels[scene], 152)
        demo3d.draw_fps_z(fb, 134, 112, 60, 60)

    # Save 6 crisp 640x480 screenshots at heroic camera angles
    shots = [
        (0, 32,  530,  "01_szdiy_3d.png"),
        (1, 55,  920,  "02_cmatrix.png"),
        (2, 72,  1200, "03_3d_tunnel.png"),
        (3, 88,  1460, "04_crt_term.png"),
        (4, 42,  700,  "05_synthwave.png"),
        (5, 64,  1060, "06_3d_donut.png"),
    ]
    for sc, tick, el, fname in shots:
        render_scene(sc, tick, el)
        out_path = os.path.join(OUT_DIR, fname)
        fb_to_image(fb, pal, scale=4).save(out_path)
        print("SAVED", fname)

    # Generate compact animated GIF cycling all 6 scenes (320x240, 15fps, ~15 frames/scene)
    gif_frames = []
    for sc in range(6):
        base_tick = 10 if sc == 0 else 40
        for f in range(16):
            tk = base_tick + f * 3
            render_scene(sc, tk, tk * 16)
            gif_frames.append(fb_to_image(fb, pal, scale=2).convert("P", palette=Image.ADAPTIVE, colors=256))

    gif_path = os.path.join(OUT_DIR, "demo_preview.gif")
    gif_frames[0].save(
        gif_path,
        save_all=True,
        append_images=gif_frames[1:],
        duration=75,
        loop=0,
        optimize=True,
    )
    print("SAVED demo_preview.gif", os.path.getsize(gif_path), "bytes")


if __name__ == "__main__":
    main()
