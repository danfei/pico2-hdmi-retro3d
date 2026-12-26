# Dual-core 160x120 @ 60Hz (640x480 4x4) 256-color HDMI Framebuffer Driver
# for Raspberry Pi Pico 2 (RP2350) with GP8..GP15 PicoDVI Rev C HDMI expansion board.
# Core 1 runs pure ARM Thumb-2 assembly (zero GC/GIL/tearing); Core 0 renders freely.

import _thread
import array
import gc
import machine
import rp2
import time
import uctypes
from machine import Pin, mem32

W = 160
H = 120

PIO0_BASE = 0x50200000
PIO0_CTRL = PIO0_BASE + 0x000
PIO0_FSTAT = PIO0_BASE + 0x004
PIO0_FDEBUG = PIO0_BASE + 0x008
PIO0_TXF0 = PIO0_BASE + 0x010
PADS_BANK0_BASE = 0x40038000

H_ACTIVE = 640
H_FP = 16
H_SYNC = 96
H_BP = 48
H_TOTAL = 800

V_ACTIVE = 480
V_FP = 10
V_SYNC = 2
V_BP = 33
V_TOTAL = 525

CTL_00 = 0x354
CTL_01 = 0x0AB
CTL_10 = 0x154
CTL_11 = 0x2AB

# Verified preset 0: picodvi_revC_inv
CLK_PIN = 8
D0_PIN = 10
D1_PIN = 12
D2_PIN = 14
INVERT_DIFF = True


@rp2.asm_pio(
    out_init=(rp2.PIO.OUT_LOW, rp2.PIO.OUT_HIGH),
    out_shiftdir=rp2.PIO.SHIFT_RIGHT,
    autopull=True,
    pull_thresh=20,
    fifo_join=rp2.PIO.JOIN_TX,
)
def _tmds_lane():
    out(pins, 2)


@rp2.asm_pio(set_init=(rp2.PIO.OUT_HIGH, rp2.PIO.OUT_LOW))
def _tmds_clk_inv():
    set(pins, 0b10) [4]
    set(pins, 0b01) [4]


def _pack_sym(sym, invert=INVERT_DIFF):
    w = 0
    if invert:
        for k in range(10):
            w |= (2 if ((sym >> k) & 1) else 1) << (k * 2)
    else:
        for k in range(10):
            w |= (1 if ((sym >> k) & 1) else 2) << (k * 2)
    return w


def _build_zero_disp_map():
    """Map every 0..255 intensity to nearest STRICTLY DVI 1.0 compliant (<=4 transitions)
    AND exact 0-disparity (5 ones, 5 zeros) 10-bit TMDS symbol.
    Avoids high-transition (7-8 transition) symbols that break HDMI receiver comma lock!"""
    exact = {}
    for d in range(256):
        # Strictly follow DVI 1.0 Stage 1 transition minimization
        n1 = 0
        x = d
        while x:
            n1 += x & 1
            x >>= 1
        qm0 = d & 1
        prev = qm0
        qm = qm0
        if n1 > 4 or (n1 == 4 and qm0 == 0):
            # XNOR (q8 = 0)
            for i in range(1, 8):
                prev = 1 ^ (prev ^ ((d >> i) & 1))
                qm |= prev << i
            q8 = 0
        else:
            # XOR (q8 = 1)
            for i in range(1, 8):
                prev = prev ^ ((d >> i) & 1)
                qm |= prev << i
            q8 = 1

        # Count ones in qm[0..7]: exact 0-disparity when n1_qm == 4
        n1_qm = 0
        x = qm
        while x:
            n1_qm += x & 1
            x >>= 1
        if n1_qm == 4:
            q9 = 1 - q8
            q_low = qm if q8 else ((~qm) & 0xFF)
            sym = q_low | (q8 << 8) | (q9 << 9)
            # Verify <= 5 transitions (strictly below 7-transition control tokens!)
            tr = 0
            for b in range(1, 10):
                if ((sym >> b) & 1) != ((sym >> (b - 1)) & 1):
                    tr += 1
            if tr <= 5:
                exact[d] = _pack_sym(sym)

    # Map every 0..255 to nearest strictly legal zero-disparity level (range 8..247)
    packed = array.array("I", (0 for _ in range(256)))
    keys = sorted(exact.keys())
    for d in range(256):
        if d in exact:
            packed[d] = exact[d]
        else:
            best_k = keys[0]
            best_dist = 999
            for k in keys:
                dist = abs(k - d)
                if dist < best_dist:
                    best_dist = dist
                    best_k = k
            packed[d] = exact[best_k]
    return packed


def _build_palette_luts():
    """Build 256-color 8-ramp x 32-level Phong palette -> (lut_b, lut_g, lut_r)."""
    zmap = _build_zero_disp_map()
    lut_b = array.array("I", (0 for _ in range(256)))
    lut_g = array.array("I", (0 for _ in range(256)))
    lut_r = array.array("I", (0 for _ in range(256)))

    # 7 shaded ramps (base RGB) + ramp 7 (synthwave sunset gradient)
    # Ramp 0: Deep Space / Silver-White (0 = pure black)
    # Ramp 1: Gold / Amber
    # Ramp 2: Cyber Cyan / Ice
    # Ramp 3: Neon Magenta / Plasma
    # Ramp 4: Emerald Green
    # Ramp 5: Ruby Red
    # Ramp 6: Royal Sapphire Blue
    ramps = (
        (210, 220, 240),  # 0: Silver/White
        (250, 232,  24),  # 1: SZDIY Neon Yellow / Gold
        ( 20, 235, 255),  # 2: Cyber Cyan
        (255,  40, 220),  # 3: Neon Magenta
        ( 35, 240, 110),  # 4: Emerald / Neon Lime
        (255,  45,  60),  # 5: Ruby Red
        ( 60, 120, 255),  # 6: Sapphire Blue
    )

    for r_idx in range(7):
        br, bg, bb = ramps[r_idx]
        for lvl in range(32):
            idx = (r_idx << 5) | lvl
            if r_idx == 0 and lvl == 0:
                rr, gg, bb_ = 0, 0, 0
            elif lvl < 24:
                # Shadow -> rich saturated diffuse
                t = (lvl + 1) / 24.0
                rr = int(br * t)
                gg = int(bg * t)
                bb_ = int(bb * t)
            else:
                # Diffuse -> bright specular white highlight
                s = (lvl - 23) / 8.0
                rr = int(br + (255 - br) * s)
                gg = int(bg + (255 - bg) * s)
                bb_ = int(bb + (255 - bb) * s)
            lut_r[idx] = zmap[min(255, max(0, rr))]
            lut_g[idx] = zmap[min(255, max(0, gg))]
            lut_b[idx] = zmap[min(255, max(0, bb_))]

    # Ramp 7 (224..255): Synthwave sky & sunset palette
    # 224..247: deep night indigo -> violet -> magenta -> fiery orange -> golden sun
    # 248..255: bright glowing neon sun & horizon yellows/whites
    stops = (
        (0,   (  6,   4,  22)),
        (8,   ( 26,   8,  64)),
        (16,  ( 95,  14, 118)),
        (22,  (210,  35, 120)),
        (27,  (255, 125,  30)),
        (31,  (255, 245, 140)),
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
                lut_r[idx] = zmap[rr]
                lut_g[idx] = zmap[gg]
                lut_b[idx] = zmap[bb_]
                break

    return lut_b, lut_g, lut_r


def _make_blank_line(lane, vsync_active):
    buf = array.array("I", (0 for _ in range(H_TOTAL)))
    if lane == 0:
        if vsync_active:
            w_n = _pack_sym(CTL_01)
            w_h = _pack_sym(CTL_00)
        else:
            w_n = _pack_sym(CTL_11)
            w_h = _pack_sym(CTL_10)
    else:
        w_n = _pack_sym(CTL_00)
        w_h = w_n
    for x in range(H_ACTIVE + H_FP):
        buf[x] = w_n
    for x in range(H_ACTIVE + H_FP, H_ACTIVE + H_FP + H_SYNC):
        buf[x] = w_h
    for x in range(H_ACTIVE + H_FP + H_SYNC, H_TOTAL):
        buf[x] = w_n
    return buf


def _init_active_slot(lane):
    """Allocate 800-word active TMDS scanline with pre-filled HBlank/HSync tail."""
    buf = array.array("I", (0 for _ in range(H_TOTAL)))
    if lane == 0:
        w_n = _pack_sym(CTL_11)
        w_h = _pack_sym(CTL_10)
    else:
        w_n = _pack_sym(CTL_00)
        w_h = w_n
    for x in range(H_ACTIVE, H_ACTIVE + H_FP):
        buf[x] = w_n
    for x in range(H_ACTIVE + H_FP, H_ACTIVE + H_FP + H_SYNC):
        buf[x] = w_h
    for x in range(H_ACTIVE + H_FP + H_SYNC, H_TOTAL):
        buf[x] = w_n
    return buf


@micropython.asm_thumb
def _core1_scanline_loop(r0):
    # Strictly AAPCS-compliant: ONLY uses r0..r7 (auto-saved by asm_thumb).
    # r7 = cfg array('I', 24) throughout entire function!
    #   +0:  dma_ctrl0_read_reg   +4:  cb0_base
    #   +8:  fb0_addr             +12: fb1_addr
    #   +16: slotA_0, +20: slotA_1, +24: slotA_2
    #   +28: slotB_0, +32: slotB_1, +36: slotB_2
    #   +40: lut0,    +44: lut1,    +48: lut2
    #   +52: active_fb (0 or 1)   +56: swap_req (0 or 1)
    #   +60: stop_flag (0 or 1)   +64: frame_count
    #   +68: next_row             +72: src_row_ptr
    #   +76: slot_base_off        +80: lane_off
    mov(r7, r0)
    mov(r1, 120)
    str(r1, [r7, 68])      # next_row = 120 (wait for first VBlank)

    label(poll_loop)
    ldr(r1, [r7, 60])      # stop_flag
    cmp(r1, 0)
    beq(not_stop)
    b(exit_loop)
    label(not_stop)

    ldr(r1, [r7, 0])       # dma_ctrl0_read_reg addr
    ldr(r1, [r1, 0])       # current ctrl0.READ_ADDR
    ldr(r2, [r7, 4])       # cb0_base
    sub(r1, r1, r2)
    lsr(r1, r1, 4)         # idx = 1..525 (active: 1..480, vblank: 481..525)

    mov(r2, 120)
    lsl(r2, r2, 2)         # 480
    cmp(r1, r2)
    bgt(in_vblank)

    # Active display (1 <= idx <= 480)
    cmp(r1, 0)
    beq(poll_loop)
    sub(r1, 1)
    lsr(r1, r1, 2)         # cur_row = 0..119
    add(r1, 1)             # cur_row + 1 = 1..120
    ldr(r2, [r7, 68])      # next_row
    cmp(r2, 120)
    bge(poll_loop)
    cmp(r2, r1)
    bgt(poll_loop)

    # Encode row = r2, then next_row = r2 + 1
    mov(r6, r2)            # r6 = row to encode
    add(r2, 1)
    str(r2, [r7, 68])      # next_row = row + 1
    b(encode_row)

    label(in_vblank)
    ldr(r2, [r7, 68])      # next_row
    cmp(r2, 1)
    beq(poll_loop)         # already prepared this VBlank

    # Increment frame_count
    ldr(r3, [r7, 64])
    add(r3, 1)
    str(r3, [r7, 64])

    # Check swap_req
    ldr(r3, [r7, 56])
    cmp(r3, 0)
    beq(no_swap)
    ldr(r4, [r7, 52])
    mov(r5, 1)
    eor(r4, r5)
    str(r4, [r7, 52])
    mov(r5, 0)
    str(r5, [r7, 56])
    label(no_swap)

    # Prepare row 0 into Slot A, set next_row = 1
    mov(r2, 1)
    str(r2, [r7, 68])
    mov(r6, 0)             # r6 = row 0

    label(encode_row)
    # r6 = row (0..119), r7 = cfg
    ldr(r1, [r7, 52])      # active_fb
    cmp(r1, 0)
    bne(use_fb1)
    ldr(r3, [r7, 8])       # fb0_addr
    b(got_fb)
    label(use_fb1)
    ldr(r3, [r7, 12])      # fb1_addr
    label(got_fb)

    # r3 += row * 160  (row*160 = (row*5)<<5)
    mov(r1, r6)
    lsl(r2, r1, 2)
    add(r1, r1, r2)
    lsl(r1, r1, 5)
    add(r3, r3, r1)
    str(r3, [r7, 72])      # save src_row_ptr

    # Slot base offset: 16 if (row & 1)==0 else 28
    mov(r1, r6)
    mov(r2, 1)
    and_(r1, r2)
    cmp(r1, 0)
    bne(use_slot_b)
    mov(r1, 16)
    b(got_slot)
    label(use_slot_b)
    mov(r1, 28)
    label(got_slot)
    str(r1, [r7, 76])      # save slot_base_off

    # Loop over 3 lanes: lane_off = 0, 4, 8
    mov(r6, 0)
    str(r6, [r7, 80])

    label(lane_loop)
    ldr(r6, [r7, 80])      # lane_off
    ldr(r1, [r7, 76])      # slot_base_off
    add(r1, r1, r6)
    add(r1, r1, r7)
    ldr(r1, [r1, 0])       # r1 = dst_ptr (640 words)

    mov(r2, r7)
    add(r2, 40)            # cfg + 40 (lut0)
    add(r2, r2, r6)
    ldr(r2, [r2, 0])       # r2 = lut_ptr (256 words)

    ldr(r0, [r7, 72])      # r0 = src_row_ptr (160 bytes)
    mov(r3, 40)            # 40 * 4 = 160 logical pixels -> 640 TMDS words

    label(pix_loop)
    ldrb(r4, [r0, 0])
    lsl(r4, r4, 2)
    add(r4, r2, r4)
    ldr(r5, [r4, 0])
    str(r5, [r1, 0])
    str(r5, [r1, 4])
    str(r5, [r1, 8])
    str(r5, [r1, 12])

    ldrb(r4, [r0, 1])
    lsl(r4, r4, 2)
    add(r4, r2, r4)
    ldr(r5, [r4, 0])
    str(r5, [r1, 16])
    str(r5, [r1, 20])
    str(r5, [r1, 24])
    str(r5, [r1, 28])

    ldrb(r4, [r0, 2])
    lsl(r4, r4, 2)
    add(r4, r2, r4)
    ldr(r5, [r4, 0])
    str(r5, [r1, 32])
    str(r5, [r1, 36])
    str(r5, [r1, 40])
    str(r5, [r1, 44])

    ldrb(r4, [r0, 3])
    lsl(r4, r4, 2)
    add(r4, r2, r4)
    ldr(r5, [r4, 0])
    str(r5, [r1, 48])
    str(r5, [r1, 52])
    str(r5, [r1, 56])
    str(r5, [r1, 60])

    add(r0, 4)
    add(r1, 64)
    sub(r3, 1)
    bne(pix_loop)

    ldr(r6, [r7, 80])
    add(r6, 4)
    str(r6, [r7, 80])
    cmp(r6, 12)
    blt(lane_loop)

    b(poll_loop)

    label(exit_loop)


def _core1_entry(cfg):
    _core1_scanline_loop(cfg)


class HDMIDisplay:
    def __init__(self):
        self.running = False
        self.dmas = []
        self.sms = []
        self.keepalive = []
        self.fb0 = bytearray(W * H)
        self.fb1 = bytearray(W * H)
        self.cfg = array.array("I", (0 for _ in range(24)))
        self.lut_b, self.lut_g, self.lut_r = _build_palette_luts()

    def back_buffer(self):
        return self.fb1 if self.cfg[13] == 0 else self.fb0

    def swap(self, wait_vsync=True):
        self.cfg[14] = 1
        if wait_vsync:
            t0 = time.ticks_ms()
            while self.cfg[14] != 0:
                if time.ticks_diff(time.ticks_ms(), t0) > 100:
                    break

    def frame_count(self):
        return self.cfg[16]

    def start(self):
        self.stop()
        # Bump RP2350 VREG to 1.20V for rock-solid dual-core 252MHz operation
        mem32[0x4010000C] = 0x5AFE00D0
        time.sleep_ms(5)
        machine.freq(252_000_000)

        # Allocate ping-pong active TMDS slots + VBlank lines (pre-fill active with valid black TMDS)
        luts = (self.lut_b, self.lut_g, self.lut_r)
        slotA = [_init_active_slot(l) for l in range(3)]
        slotB = [_init_active_slot(l) for l in range(3)]
        for l in range(3):
            bk = luts[l][0]
            sa = slotA[l]; sb = slotB[l]
            for x in range(H_ACTIVE):
                sa[x] = bk
                sb[x] = bk
        vporch = [_make_blank_line(l, False) for l in range(3)]
        vsync = [_make_blank_line(l, True) for l in range(3)]
        self.keepalive.extend(slotA + slotB + vporch + vsync)

        # Configure PIO0 state machines
        lane_pins = (D0_PIN, D1_PIN, D2_PIN)
        sm0 = rp2.StateMachine(0, _tmds_lane, freq=252_000_000, out_base=Pin(lane_pins[0]))
        sm1 = rp2.StateMachine(1, _tmds_lane, freq=252_000_000, out_base=Pin(lane_pins[1]))
        sm2 = rp2.StateMachine(2, _tmds_lane, freq=252_000_000, out_base=Pin(lane_pins[2]))
        sm3 = rp2.StateMachine(3, _tmds_clk_inv, freq=252_000_000, set_base=Pin(CLK_PIN))
        self.sms = [sm0, sm1, sm2, sm3]

        # Fast slew + 8mA drive on GP8..GP15
        for gp in range(8, 16):
            pad_addr = PADS_BANK0_BASE + 4 + gp * 4
            val = mem32[pad_addr]
            mem32[pad_addr] = (val & ~0x31) | 0x21

        # Build 3-channel DMA loops (ping-pong Slot A / Slot B every 4 physical lines!)
        cb_starts = []
        for lane in range(3):
            a_addr = uctypes.addressof(slotA[lane])
            b_addr = uctypes.addressof(slotB[lane])
            vp_addr = uctypes.addressof(vporch[lane])
            vs_addr = uctypes.addressof(vsync[lane])

            d_data = rp2.DMA()
            d_ctrl = rp2.DMA()
            d_rst = rp2.DMA()
            self.dmas.extend([d_data, d_ctrl, d_rst])

            data_base = uctypes.addressof(d_data.registers)
            ctrl_base = uctypes.addressof(d_ctrl.registers)
            txf_addr = PIO0_TXF0 + lane * 4

            cw_norm = d_data.pack_ctrl(
                size=2, inc_read=True, inc_write=False,
                treq_sel=lane, chain_to=d_ctrl.channel, high_pri=True,
            )
            cw_last = d_data.pack_ctrl(
                size=2, inc_read=True, inc_write=False,
                treq_sel=lane, chain_to=d_rst.channel, high_pri=True,
            )

            cb = array.array("I", (0 for _ in range(V_TOTAL * 4)))
            for y in range(V_TOTAL):
                if y < V_ACTIVE:
                    la = b_addr if ((y >> 2) & 1) else a_addr
                elif y < V_ACTIVE + V_FP:
                    la = vp_addr
                elif y < V_ACTIVE + V_FP + V_SYNC:
                    la = vs_addr
                else:
                    la = vp_addr
                off = y * 4
                cb[off + 0] = la
                cb[off + 1] = txf_addr
                cb[off + 2] = H_TOTAL
                cb[off + 3] = cw_last if (y == V_TOTAL - 1) else cw_norm

            cb_addr = uctypes.addressof(cb)
            cb_start = array.array("I", [cb_addr])
            self.keepalive.extend([cb, cb_start])

            d_rst.config(
                read=uctypes.addressof(cb_start),
                write=ctrl_base + 0x3C,
                count=1,
                ctrl=d_rst.pack_ctrl(
                    size=2, inc_read=False, inc_write=False,
                    treq_sel=0x3F, chain_to=d_rst.channel, high_pri=True,
                ),
                trigger=False,
            )
            d_ctrl.config(
                read=cb_addr,
                write=data_base + 0x00,
                count=4,
                ctrl=d_ctrl.pack_ctrl(
                    size=2, inc_read=True, inc_write=True,
                    ring_size=4, ring_sel=True,
                    treq_sel=0x3F, chain_to=d_ctrl.channel, high_pri=True,
                ),
                trigger=False,
            )
            cb_starts.append((ctrl_base, cb_addr))

        # Populate Core 1 cfg struct
        cfg = self.cfg
        cfg[0] = cb_starts[0][0] + 0x00  # ctrl_dma_0 READ_ADDR hardware register
        cfg[1] = cb_starts[0][1]         # cb0_base
        cfg[2] = uctypes.addressof(self.fb0)
        cfg[3] = uctypes.addressof(self.fb1)
        cfg[4] = uctypes.addressof(slotA[0])
        cfg[5] = uctypes.addressof(slotA[1])
        cfg[6] = uctypes.addressof(slotA[2])
        cfg[7] = uctypes.addressof(slotB[0])
        cfg[8] = uctypes.addressof(slotB[1])
        cfg[9] = uctypes.addressof(slotB[2])
        cfg[10] = uctypes.addressof(self.lut_b)
        cfg[11] = uctypes.addressof(self.lut_g)
        cfg[12] = uctypes.addressof(self.lut_r)
        cfg[13] = 0  # active_fb = 0
        cfg[14] = 0  # swap_req = 0
        cfg[15] = 0  # stop_flag = 0
        cfg[16] = 0  # frame_count = 0

        # Pre-fill PIO0 TX FIFOs and start all 4 SMs synchronously
        for ctrl_base, cb_addr in cb_starts:
            mem32[ctrl_base + 0x3C] = cb_addr
        time.sleep_us(50)
        mem32[PIO0_FDEBUG] = 0x0F0F0F0F
        mem32[PIO0_CTRL] = (mem32[PIO0_CTRL] & ~0xF0F) | 0xF0F

        # Launch Core 1 pure Thumb-2 scanline engine
        _thread.start_new_thread(_core1_entry, (cfg,))
        self.running = True

    def stop(self):
        if self.running:
            self.cfg[15] = 1
            for _ in range(4):
                try:
                    time.sleep_ms(10)
                except KeyboardInterrupt:
                    pass
        mem32[PIO0_CTRL] &= ~0xF
        for d in self.dmas:
            try:
                d.active(0)
                d.close()
            except Exception:
                pass
        self.dmas = []
        for sm in self.sms:
            try:
                sm.active(0)
            except Exception:
                pass
        self.sms = []
        self.keepalive = []
        try:
            rp2.PIO(0).remove_program()
        except Exception:
            pass
        self.running = False
        gc.collect()


# --- Fast @micropython.viper 2D/3D Rasterizer Primitives for 160x120 ---
# All viper functions take <= 2 arguments for 100% ARM Thumb ABI safety.

_ARGS = array.array("i", (0, 0, 0, 0, 0, 0, 0, 0))


@micropython.asm_thumb
def clear_fb(r0, r1):
    # Fill 19,200 bytes (1200 * 16 bytes) at r0 with byte r1
    mov(r3, 0xFF)
    and_(r1, r3)
    lsl(r3, r1, 8)
    orr(r1, r3)
    lsl(r3, r1, 16)
    orr(r1, r3)
    mov(r2, 150)
    lsl(r2, r2, 3)  # 1200
    label(loop)
    str(r1, [r0, 0])
    str(r1, [r0, 4])
    str(r1, [r0, 8])
    str(r1, [r0, 12])
    add(r0, 16)
    sub(r2, 1)
    bne(loop)


@micropython.asm_thumb
def copy_fb(r0, r1):
    # Copy 19,200 bytes (1200 * 16 bytes) from r1 to r0
    mov(r2, 150)
    lsl(r2, r2, 3)  # 1200
    label(loop)
    ldr(r3, [r1, 0])
    str(r3, [r0, 0])
    ldr(r3, [r1, 4])
    str(r3, [r0, 4])
    ldr(r3, [r1, 8])
    str(r3, [r0, 8])
    ldr(r3, [r1, 12])
    str(r3, [r0, 12])
    add(r0, 16)
    add(r1, 16)
    sub(r2, 1)
    bne(loop)


@micropython.viper
def _fill_rect_v(fb: ptr8, p: ptr32):
    x0: int = p[0]
    y0: int = p[1]
    x1: int = p[2]
    y1: int = p[3]
    c: int = p[4] & 0xFF
    if x0 < 0:
        x0 = 0
    if y0 < 0:
        y0 = 0
    if x1 > 159:
        x1 = 159
    if y1 > 119:
        y1 = 119
    if x0 > x1 or y0 > y1:
        return
    for y in range(y0, y1 + 1):
        off: int = y * 160
        for x in range(x0, x1 + 1):
            fb[off + x] = c


def fill_rect(fb, x0, y0, x1, y1, color):
    a = _ARGS
    a[0] = x0; a[1] = y0; a[2] = x1; a[3] = y1; a[4] = color
    _fill_rect_v(fb, a)


@micropython.viper
def _draw_line_v(fb: ptr8, p: ptr32):
    x0: int = p[0]
    y0: int = p[1]
    x1: int = p[2]
    y1: int = p[3]
    c: int = p[4] & 0xFF
    dx: int = x1 - x0
    dy: int = y1 - y0
    sx: int = 1
    sy: int = 1
    if dx < 0:
        dx = -dx
        sx = -1
    if dy < 0:
        dy = -dy
        sy = -1
    err: int = dx - dy
    while True:
        if x0 >= 0 and x0 < 160 and y0 >= 0 and y0 < 120:
            fb[y0 * 160 + x0] = c
        if x0 == x1 and y0 == y1:
            break
        e2: int = err << 1
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy


def draw_line(fb, x0, y0, x1, y1, color):
    a = _ARGS
    a[0] = x0; a[1] = y0; a[2] = x1; a[3] = y1; a[4] = color
    _draw_line_v(fb, a)


@micropython.viper
def _fill_tri_v(fb: ptr8, p: ptr32):
    x0: int = p[0]
    y0: int = p[1]
    x1: int = p[2]
    y1: int = p[3]
    x2: int = p[4]
    y2: int = p[5]
    c: int = p[6] & 0xFF

    # Sort vertices by y ascending: y0 <= y1 <= y2
    t: int = 0
    if y0 > y1:
        t = y0; y0 = y1; y1 = t
        t = x0; x0 = x1; x1 = t
    if y1 > y2:
        t = y1; y1 = y2; y2 = t
        t = x1; x1 = x2; x2 = t
    if y0 > y1:
        t = y0; y0 = y1; y1 = t
        t = x0; x0 = x1; x1 = t

    if y2 < 0 or y0 >= 120 or y0 == y2:
        return

    dy02: int = y2 - y0
    dx02: int = ((x2 - x0) << 16) // dy02

    # Upper half: y0 .. y1
    if y1 > y0:
        dx01: int = ((x1 - x0) << 16) // (y1 - y0)
        xa: int = x0 << 16
        xb: int = x0 << 16
        ya: int = y0
        yb: int = y1
        if ya < 0:
            skip: int = -ya
            xa += dx02 * skip
            xb += dx01 * skip
            ya = 0
        if yb > 120:
            yb = 120
        for y in range(ya, yb):
            xl: int = xa >> 16
            xr: int = xb >> 16
            if xl > xr:
                t = xl; xl = xr; xr = t
            if xl < 0:
                xl = 0
            if xr > 159:
                xr = 159
            if xl <= xr:
                off: int = y * 160
                for x in range(xl, xr + 1):
                    fb[off + x] = c
            xa += dx02
            xb += dx01

    # Lower half: y1 .. y2
    if y2 > y1:
        dx12: int = ((x2 - x1) << 16) // (y2 - y1)
        xa = (x0 << 16) + dx02 * (y1 - y0)
        xb = x1 << 16
        ya = y1
        yb = y2 + 1
        if ya < 0:
            skip = -ya
            xa += dx02 * skip
            xb += dx12 * skip
            ya = 0
        if yb > 120:
            yb = 120
        for y in range(ya, yb):
            xl = xa >> 16
            xr = xb >> 16
            if xl > xr:
                t = xl; xl = xr; xr = t
            if xl < 0:
                xl = 0
            if xr > 159:
                xr = 159
            if xl <= xr:
                off = y * 160
                for x in range(xl, xr + 1):
                    fb[off + x] = c
            xa += dx02
            xb += dx12


def fill_tri(fb, x0, y0, x1, y1, x2, y2, color):
    a = _ARGS
    a[0] = x0; a[1] = y0; a[2] = x1; a[3] = y1
    a[4] = x2; a[5] = y2; a[6] = color
    _fill_tri_v(fb, a)
