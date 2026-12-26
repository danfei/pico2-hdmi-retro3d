# Raspberry Pi Pico 2 (RP2350) HDMI/DVI Hardware Test
# Pure MicroPython PIO + DMA 640x480@60Hz TMDS test pattern + EDID/DDC/GPIO check

import array
import gc
import machine
import rp2
import time
import uctypes
from machine import Pin, SoftI2C, mem32

PIO0_BASE = 0x50200000
PIO0_CTRL = PIO0_BASE + 0x000
PIO0_FSTAT = PIO0_BASE + 0x004
PIO0_FDEBUG = PIO0_BASE + 0x008
PIO0_TXF0 = PIO0_BASE + 0x010
PADS_BANK0_BASE = 0x40038000

# Standard 640x480@60Hz VESA timing (pixel clock = 25.2 MHz, sys_clk = 252 MHz)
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

# DVI 1.0 TMDS control tokens (C1, C0)
CTL_00 = 0x354  # C1=0, C0=0
CTL_01 = 0x0AB  # C1=0, C0=1
CTL_10 = 0x154  # C1=1, C0=0
CTL_11 = 0x2AB  # C1=1, C0=1

# Candidate pinouts for GP8..GP15 HDMI expansion boards
# (name, clk_pin, d0_pin, d1_pin, d2_pin, invert_diffpairs)
PRESETS = [
    ("picodvi_revC_inv",  8, 10, 12, 14, True),   # Luke Wren PicoDVI Rev C / Waveshare
    ("picodvi_revC_norm", 8, 10, 12, 14, False),
    ("hdmi_order_inv",   14, 12, 10,  8, True),   # Physical HDMI pin order D2..CLK
    ("hdmi_order_norm",  14, 12, 10,  8, False),
]

# Minimal 5x7 font for "PICO2 HDMI OK 640x480"
FONT5X7 = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11),
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E),
    "2": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02),
    "6": (0x0E, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x0E),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11),
}

@rp2.asm_pio(
    out_init=(rp2.PIO.OUT_LOW, rp2.PIO.OUT_HIGH),
    out_shiftdir=rp2.PIO.SHIFT_RIGHT,
    autopull=True,
    pull_thresh=20,
    fifo_join=rp2.PIO.JOIN_TX,
)
def _tmds_lane():
    out(pins, 2)

@rp2.asm_pio(set_init=(rp2.PIO.OUT_LOW, rp2.PIO.OUT_HIGH))
def _tmds_clk_norm():
    set(pins, 0b01) [4]
    set(pins, 0b10) [4]

@rp2.asm_pio(set_init=(rp2.PIO.OUT_HIGH, rp2.PIO.OUT_LOW))
def _tmds_clk_inv():
    set(pins, 0b10) [4]
    set(pins, 0b01) [4]


def _pack_sym(sym, invert):
    w = 0
    if invert:
        for k in range(10):
            w |= (2 if ((sym >> k) & 1) else 1) << (k * 2)
    else:
        for k in range(10):
            w |= (1 if ((sym >> k) & 1) else 2) << (k * 2)
    return w


def _tmds_encode_byte(d, cnt):
    # Count ones in d
    n1 = 0
    x = d
    while x:
        n1 += x & 1
        x >>= 1

    # Stage 1: 9-bit transition-minimized symbol
    qm0 = d & 1
    qm = qm0
    prev = qm0
    if n1 > 4 or (n1 == 4 and qm0 == 0):
        # XNOR
        for i in range(1, 8):
            prev = 1 ^ (prev ^ ((d >> i) & 1))
            qm |= prev << i
        qm8 = 0
    else:
        # XOR
        for i in range(1, 8):
            prev = prev ^ ((d >> i) & 1)
            qm |= prev << i
        qm8 = 1

    n1_qm = 0
    x = qm
    while x:
        n1_qm += x & 1
        x >>= 1
    n0_qm = 8 - n1_qm

    # Stage 2: DC balance
    if cnt == 0 or n1_qm == n0_qm:
        q9 = 1 - qm8
        q8 = qm8
        q_low = qm if qm8 else ((~qm) & 0xFF)
        if qm8 == 0:
            cnt += n0_qm - n1_qm
        else:
            cnt += n1_qm - n0_qm
    else:
        if (cnt > 0 and n1_qm > n0_qm) or (cnt < 0 and n0_qm > n1_qm):
            q9 = 1
            q8 = qm8
            q_low = (~qm) & 0xFF
            cnt += (2 * qm8) + (n0_qm - n1_qm)
        else:
            q9 = 0
            q8 = qm8
            q_low = qm
            cnt += (-2 * (1 - qm8)) + (n1_qm - n0_qm)

    sym = q_low | (q8 << 8) | (q9 << 9)
    return sym, cnt


def _encode_scanline(pixels_8bit, lane, invert):
    """Build 800-word packed differential TMDS scanline for one lane (0=B,1=G,2=R)."""
    buf = array.array("I", (0 for _ in range(H_TOTAL)))
    cnt = 0
    # Cache for fast encoding of repeated byte+cnt pairs
    cache = {}
    for x in range(H_ACTIVE):
        v = pixels_8bit[x]
        key = (v << 8) | (cnt + 64)
        res = cache.get(key)
        if res is None:
            sym, ncnt = _tmds_encode_byte(v, cnt)
            pw = _pack_sym(sym, invert)
            res = (pw, ncnt)
            cache[key] = res
        buf[x] = res[0]
        cnt = res[1]

    if lane == 0:
        w_n = _pack_sym(CTL_11, invert)  # VSync=1, HSync=1
        w_h = _pack_sym(CTL_10, invert)  # VSync=1, HSync=0 (HSync active low)
    else:
        w_n = _pack_sym(CTL_00, invert)
        w_h = w_n

    p = H_ACTIVE
    for i in range(H_FP):
        buf[p + i] = w_n
    p += H_FP
    for i in range(H_SYNC):
        buf[p + i] = w_h
    p += H_SYNC
    for i in range(H_BP):
        buf[p + i] = w_n
    return buf


def _make_blank_line(lane, vsync_active, invert):
    buf = array.array("I", (0 for _ in range(H_TOTAL)))
    if lane == 0:
        if vsync_active:
            w_n = _pack_sym(CTL_01, invert)  # VSync=0, HSync=1
            w_h = _pack_sym(CTL_00, invert)  # VSync=0, HSync=0
        else:
            w_n = _pack_sym(CTL_11, invert)  # VSync=1, HSync=1
            w_h = _pack_sym(CTL_10, invert)  # VSync=1, HSync=0
    else:
        w_n = _pack_sym(CTL_00, invert)
        w_h = w_n

    for x in range(H_ACTIVE + H_FP):
        buf[x] = w_n
    for x in range(H_ACTIVE + H_FP, H_ACTIVE + H_FP + H_SYNC):
        buf[x] = w_h
    for x in range(H_ACTIVE + H_FP + H_SYNC, H_TOTAL):
        buf[x] = w_n
    return buf


class HDMIController:
    def __init__(self):
        self.running = False
        self.dmas = []
        self.sms = []
        self.keepalive = []
        self.preset_idx = 0

    def stop(self):
        # Disable SM0..3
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

    def _build_pattern_lines(self, invert):
        # 8 SMPTE vertical bars: White, Yellow, Cyan, Green, Magenta, Red, Blue, Black
        bars = [
            (255, 255, 255),
            (255, 255, 0),
            (0, 255, 255),
            (0, 255, 0),
            (255, 0, 255),
            (255, 0, 0),
            (0, 0, 255),
            (0, 0, 0),
        ]
        # 1. White border line
        border_rgb = [bytearray([255] * H_ACTIVE) for _ in range(3)]
        # 2. Color bar line (with 4px white left/right border)
        bar_rgb = [bytearray(H_ACTIVE) for _ in range(3)]
        for x in range(H_ACTIVE):
            if x < 4 or x >= H_ACTIVE - 4:
                r, g, b = 255, 255, 255
            else:
                r, g, b = bars[(x * 8) // H_ACTIVE]
            bar_rgb[0][x] = b
            bar_rgb[1][x] = g
            bar_rgb[2][x] = r

        # 3. Dark banner background line
        dark_rgb = [bytearray(H_ACTIVE) for _ in range(3)]
        for x in range(H_ACTIVE):
            if x < 4 or x >= H_ACTIVE - 4:
                dark_rgb[0][x] = dark_rgb[1][x] = dark_rgb[2][x] = 255
            else:
                dark_rgb[0][x] = 32
                dark_rgb[1][x] = 16
                dark_rgb[2][x] = 16

        # 4. 7 text rows for "PICO2 HDMI OK" (scale 6x horizontally, 8x vertically -> centered)
        text = "PICO2 HDMI OK"
        scale_x = 6
        char_w = 6 * scale_x
        total_w = len(text) * char_w - scale_x
        x0 = (H_ACTIVE - total_w) // 2
        text_rows_rgb = []
        for row in range(7):
            rr = [bytearray(dark_rgb[0]), bytearray(dark_rgb[1]), bytearray(dark_rgb[2])]
            for ci, ch in enumerate(text):
                bits = FONT5X7.get(ch, FONT5X7[" "])[row]
                cx = x0 + ci * char_w
                for bit in range(5):
                    if bits & (1 << (4 - bit)):
                        px = cx + bit * scale_x
                        for dx in range(scale_x):
                            rr[0][px + dx] = 0     # B
                            rr[1][px + dx] = 255   # G (bright yellow-white text)
                            rr[2][px + dx] = 255   # R
            text_rows_rgb.append(rr)

        # Encode all unique scanlines for each lane (0=B, 1=G, 2=R)
        encoded = [[], [], []]
        for lane in range(3):
            b_vporch = _make_blank_line(lane, False, invert)
            b_vsync = _make_blank_line(lane, True, invert)
            b_border = _encode_scanline(border_rgb[lane], lane, invert)
            b_bars = _encode_scanline(bar_rgb[lane], lane, invert)
            b_dark = _encode_scanline(dark_rgb[lane], lane, invert)
            b_txt = [_encode_scanline(text_rows_rgb[r][lane], lane, invert) for r in range(7)]
            encoded[lane] = (b_vporch, b_vsync, b_border, b_bars, b_dark, b_txt)
        return encoded

    def start(self, preset_idx=0):
        self.stop()
        self.preset_idx = preset_idx
        name, clk_pin, d0_pin, d1_pin, d2_pin, invert = PRESETS[preset_idx]
        lane_pins = (d0_pin, d1_pin, d2_pin)

        # Switch to 252 MHz (exact 10x 25.2 MHz pixel clock)
        machine.freq(252_000_000)

        encoded = self._build_pattern_lines(invert)
        self.keepalive.append(encoded)

        # Set up PIO0 state machines (disabled initially)
        sm0 = rp2.StateMachine(0, _tmds_lane, freq=252_000_000, out_base=Pin(lane_pins[0]))
        sm1 = rp2.StateMachine(1, _tmds_lane, freq=252_000_000, out_base=Pin(lane_pins[1]))
        sm2 = rp2.StateMachine(2, _tmds_lane, freq=252_000_000, out_base=Pin(lane_pins[2]))
        clk_prog = _tmds_clk_inv if invert else _tmds_clk_norm
        sm3 = rp2.StateMachine(3, clk_prog, freq=252_000_000, set_base=Pin(clk_pin))
        self.sms = [sm0, sm1, sm2, sm3]

        # Configure fast slew + 8mA drive on GP8..GP15 (after PIO pin init)
        for gp in range(8, 16):
            pad_addr = PADS_BANK0_BASE + 4 + gp * 4
            val = mem32[pad_addr]
            mem32[pad_addr] = (val & ~0x31) | 0x21  # DRIVE=8mA (2<<4), SLEWFAST=1

        # Set up 3-channel hardware-looping DMA per data lane
        ctrl_dmas = []
        cb_starts = []
        for lane in range(3):
            b_vporch, b_vsync, b_border, b_bars, b_dark, b_txt = encoded[lane]
            addr_vporch = uctypes.addressof(b_vporch)
            addr_vsync = uctypes.addressof(b_vsync)
            addr_border = uctypes.addressof(b_border)
            addr_bars = uctypes.addressof(b_bars)
            addr_dark = uctypes.addressof(b_dark)
            addr_txt = [uctypes.addressof(b) for b in b_txt]

            d_data = rp2.DMA()
            d_ctrl = rp2.DMA()
            d_rst = rp2.DMA()
            self.dmas.extend([d_data, d_ctrl, d_rst])

            data_base = uctypes.addressof(d_data.registers)
            ctrl_base = uctypes.addressof(d_ctrl.registers)
            txf_addr = PIO0_TXF0 + lane * 4

            ctrl_word_norm = d_data.pack_ctrl(
                size=2,
                inc_read=True,
                inc_write=False,
                treq_sel=lane,  # DREQ_PIO0_TX0/1/2
                chain_to=d_ctrl.channel,
                high_pri=True,
            )
            ctrl_word_last = d_data.pack_ctrl(
                size=2,
                inc_read=True,
                inc_write=False,
                treq_sel=lane,
                chain_to=d_rst.channel,
                high_pri=True,
            )

            cb = array.array("I", (0 for _ in range(V_TOTAL * 4)))
            for y in range(V_TOTAL):
                if y < V_ACTIVE:
                    if y < 4 or y >= V_ACTIVE - 4:
                        la = addr_border
                    elif 196 <= y < 284:
                        # Banner box in center
                        if 212 <= y < 268:
                            la = addr_txt[(y - 212) // 8]
                        else:
                            la = addr_dark
                    else:
                        la = addr_bars
                elif y < V_ACTIVE + V_FP:
                    la = addr_vporch
                elif y < V_ACTIVE + V_FP + V_SYNC:
                    la = addr_vsync
                else:
                    la = addr_vporch

                off = y * 4
                cb[off + 0] = la
                cb[off + 1] = txf_addr
                cb[off + 2] = H_TOTAL
                cb[off + 3] = ctrl_word_last if (y == V_TOTAL - 1) else ctrl_word_norm

            cb_addr = uctypes.addressof(cb)
            cb_start = array.array("I", [cb_addr])
            self.keepalive.extend([cb, cb_start])

            # Configure reset DMA (writes cb_addr into ctrl's AL3_READ_ADDR_TRIG)
            d_rst.config(
                read=uctypes.addressof(cb_start),
                write=ctrl_base + 0x3C,
                count=1,
                ctrl=d_rst.pack_ctrl(
                    size=2,
                    inc_read=False,
                    inc_write=False,
                    treq_sel=0x3F,
                    chain_to=d_rst.channel,
                    high_pri=True,
                ),
                trigger=False,
            )

            # Configure ctrl DMA (writes 4 words to data Alias 0, wrapping write addr every 16 bytes)
            d_ctrl.config(
                read=cb_addr,
                write=data_base + 0x00,
                count=4,
                ctrl=d_ctrl.pack_ctrl(
                    size=2,
                    inc_read=True,
                    inc_write=True,
                    ring_size=4,
                    ring_sel=True,
                    treq_sel=0x3F,
                    chain_to=d_ctrl.channel,
                    high_pri=True,
                ),
                trigger=False,
            )

            ctrl_dmas.append(d_ctrl)
            cb_starts.append((ctrl_base, cb_addr))

        # Pre-fill PIO0 TX FIFOs before starting SMs
        for ctrl_base, cb_addr in cb_starts:
            mem32[ctrl_base + 0x3C] = cb_addr

        # Wait briefly for FIFOs to fill
        time.sleep_us(50)

        # Clear sticky FDEBUG flags
        mem32[PIO0_FDEBUG] = 0x0F0F0F0F

        # Start all 4 PIO0 state machines synchronously on the exact same clock edge!
        mem32[PIO0_CTRL] = (mem32[PIO0_CTRL] & ~0xF0F) | 0xF0F
        self.running = True
        self._ctrl_dmas = ctrl_dmas
        return name

    def check_health(self, sample_ms=1000):
        # Clear FDEBUG sticky flags
        mem32[PIO0_FDEBUG] = 0x0F0F0F0F
        c0 = self._ctrl_dmas[0]
        t0 = time.ticks_ms()
        # Count frame wraps on lane 0 ctrl.read
        prev_r = c0.read
        wraps = 0
        while time.ticks_diff(time.ticks_ms(), t0) < sample_ms:
            r = c0.read
            if r < prev_r:
                wraps += 1
            prev_r = r
        dt = time.ticks_diff(time.ticks_ms(), t0)
        fdebug = mem32[PIO0_FDEBUG]
        fstat = mem32[PIO0_FSTAT]
        txstall = (fdebug >> 24) & 0xF
        return {
            "preset": PRESETS[self.preset_idx][0],
            "freq_hz": machine.freq(),
            "frames_counted": wraps,
            "elapsed_ms": dt,
            "fps_est": (wraps * 1000.0) / dt if dt else 0.0,
            "txstall_mask": txstall,
            "fstat": hex(fstat),
            "fdebug": hex(fdebug),
            "dma_active": [self.dmas[0].active(), self.dmas[3].active(), self.dmas[6].active()],
        }


hdmi = HDMIController()
