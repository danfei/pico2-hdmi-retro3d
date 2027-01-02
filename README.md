# Pico 2 HDMI Retro 3D & Hacker Showcase (`pico2-hdmi-retro3d`)

> **Pure MicroPython + Dual-Core RP2350 (`PIO0` + `9× DMA` + ARM Thumb-2 + `@micropython.viper`)**  
> 在 **Raspberry Pi Pico 2 (RP2350)** + 无源电阻网络 HDMI 扩展板上，无需编译 C/C++ 固件、无需刷写 UF2，直接用官方原版 MicroPython 实现 **640×480 @ 60 Hz** 无撕裂双缓冲视频输出，全场景锁定 **60 FPS** 的复古计算机与实时 3D 动效展示（含 **SZDIY** 立体 3D Logo、Matrix 数字雨、矢量 3D 隧道、CRT 终端示波器、Synthwave 落日与经典 3D 圆环）。

<p align="center">
  <img src="docs/images/demo_preview.gif" alt="Pico 2 HDMI Retro 3D Showcase Preview" width="480" />
</p>

---

## 画面预览（6 场景 60 FPS 实拍级渲染）

以下截图由 [`tools/render_screenshots.py`](tools/render_screenshots.py) 直接调用板载 [`firmware/demo3d.py`](firmware/demo3d.py) 同一套几何、字体与 DVI 1.0 量化调色板按 4× 像素点对点生成，与实机 HDMI 输出完全一致：

| 1. `SZDIY 3D`（3D 挤出 Logo + 数字雨） | 2. `CMATRIX`（40 列复古字符雨） |
| :---: | :---: |
| ![SZDIY 3D](docs/images/01_szdiy_3d.png) | ![CMATRIX](docs/images/02_cmatrix.png) |

| 3. `3D TUNNEL`（3D 旋转矢量隧道） | 4. `CRT TERM`（绿屏终端 + 双示波器） |
| :---: | :---: |
| ![3D TUNNEL](docs/images/03_3d_tunnel.png) | ![CRT TERM](docs/images/04_crt_term.png) |

| 5. `SYNTHWAVE`（复古落日 + 透视网格） | 6. `3D DONUT`（经典 3D 光照圆环） |
| :---: | :---: |
| ![SYNTHWAVE](docs/images/05_synthwave.png) | ![3D DONUT](docs/images/06_3d_donut.png) |

---

## 核心特性

- **纯 MicroPython 开箱即用**：直接运行在官方 `MicroPython v1.26.1 (Raspberry Pi Pico2 with RP2350)` 之上，无需安装 Pico SDK 或按住 BOOTSEL 刷机。
- **双核零撕裂 HDMI 引擎（`firmware/hdmi_fb.py`）**：
  - 物理时序标准 VESA **`640×480 @ 60.0 Hz`**（系统时钟 252 MHz / 像素时钟 25.2 MHz，RP2350 核心电压经 `POWMAN` 提升至 `1.20V` 确保双核高频稳定）。
  - **9 路全硬件循环 DMA + PIO0 4 状态机同步输出**：每条 TMDS 数据通道使用 `Data → Ctrl → Reset` 三通道硬件链式循环，CPU 零干预、零 FIFO 欠载（`PIO0 FDEBUG = 0x0`）。
  - **Core 1 纯 ARM Thumb-2 内联汇编（`@micropython.asm_thumb`）**：紧跟 DMA 扫描线在 Slot A / Slot B 双行缓冲间实时查表编码，VBlank 期间原子切换双帧缓冲（`fb0`/`fb1`），彻底消除撕裂，且严格只用 `r0–r7` 保证 ARM AAPCS 安全。
  - **严格 DVI 1.0 零直流偏置 256 色调色板**：仅选取严格满足 DVI 1.0 最小跳变规则（跳变 ≤ 5 次、与 7 次跳变的消隐控制字符彻底隔离）且精确 5 个 `1` / 5 个 `0` 的 10-bit TMDS 符号，构造 8 组 × 32 级 Phong 光照色阶。
- **60 FPS 零内存分配渲染管线（`firmware/demo3d.py`）**：
  - 全预分配定长 `array`/`bytearray` 缓冲 + Q12 定点 3D 变换 + 背面剔除 + Lambert 漫反射 / Blinn-Phong 高光 + 原地壳排序画家算法 + `@micropython.viper` 扫描线光栅化，循环内零堆分配，支持长时间插电连续运行。
- **插电自动启动（`firmware/main.py`）**：上电等待 1.5 秒缓冲（方便接电脑时用 `Ctrl-C` 中断维护）后自动全屏循环播放，支持任意 5V USB 电源独立驱动展示。

---

## 实测性能（RP2350 @ 252 MHz）

| 场景 | 画面内容 | 单帧渲染耗时 | 实测帧率（VSync 锁定） |
| :--- | :--- | :---: | :---: |
| **`SZDIY 3D`** | 25 块合并立体挤出 `SZ / DIY` 3D Logo + 背景暗绿数字雨 | `8.9 ms` | **60 FPS** |
| **`CMATRIX`** | 40×20 列复古绿磷黑客数字雨（白亮雨头 + 原地字符跳变） | `1.1 ms` | **60 FPS** |
| **`3D TUNNEL`** | 无限穿越旋转 3D 矢量隧道 + 中心自转荧光线框立方体 | `4.9 ms` | **60 FPS** |
| **`CRT TERM`** | CRT 扫描线绿屏终端 + 滚动日志/十六进制转储 + 双栏示波器 | `4.0 ms` | **60 FPS** |
| **`SYNTHWAVE`** | 80 年代条纹落日 + 滚动 3D 透视霓虹网格 + 线框高光二十面体 | `4.5 ms` | **60 FPS** |
| **`3D DONUT`** | 280 面 Phong 光照 3D 旋转圆环（致敬 `donut.c`）+ 3D 星空 | `6.9 ms` | **60 FPS** |

---

## 系统架构

```mermaid
flowchart LR
    subgraph Core0["Core 0 (252 MHz) - 3D / Retro 渲染"]
        R["demo3d.py\n@micropython.viper\n3D变换 / 光照 / 排序 / 光栅化"]
        FB0["fb0 / fb1\n160x120 8-bit 双帧缓冲"]
        R -->|"绘制至后缓冲\nVBlank 原子交换"| FB0
    end

    subgraph Core1["Core 1 (252 MHz) - Thumb-2 扫描线编码"]
        ASM["_core1_scanline_loop\n@micropython.asm_thumb\n每行 160px -> 640 words (~34us)"]
        LUT["256色 零偏置\nDVI 1.0 TMDS 查表"]
        SLOTS["Slot A / Slot B\n乒乓 TMDS 行缓冲"]
        FB0 --> ASM
        LUT --> ASM
        ASM -->|"4x 水平 & 4x 垂直放大"| SLOTS
    end

    subgraph HW["RP2350 硬件外设 (零 CPU 占用)"]
        DMA["9x DMA 通道\n(Data -> Ctrl -> Reset 硬件闭环)"]
        PIO["PIO0 SM0..SM3\n252 Mbps 差分 TMDS + 25.2 MHz CLK"]
        HDMI["HDMI 接口 (GP8..GP15)\n640x480 @ 60.0 Hz"]
        SLOTS --> DMA --> PIO --> HDMI
    end
```

---

## 硬件连接与引脚定义

本项目默认适配 **GP08–GP15 差分线序（PicoDVI Rev C / 常见 Pico HDMI 扩展板）**，并在板载 `firmware/hdmi_test.py` 中内置了 4 组预设及 EDID 自动读取诊断。

| Pico 2 GPIO | 物理引脚 | HDMI 信号 | 说明 |
| :---: | :---: | :--- | :--- |
| **GP08 / GP09** | Pin 11 / 12 | `TMDS CLK-` / `CLK+` | 25.2 MHz 像素时钟差分对（经 220–270Ω 串联电阻） |
| **GP10 / GP11** | Pin 14 / 15 | `TMDS D0-` / `D0+` | 蓝色通道 + HSync / VSync 控制字符 |
| **GP12 / GP13** | Pin 16 / 17 | `TMDS D1-` / `D1+` | 绿色通道 |
| **GP14 / GP15** | Pin 19 / 20 | `TMDS D2-` / `D2+` | 红色通道 |
| **GP18 / GP19** | Pin 24 / 25 | `DDC SDA` / `SCL` | I2C 读取显示器 EDID（地址 `0x50`） |
| **GP20** | Pin 26 | `HPD / CEC` | 热插拔检测 / 辅助引脚 |

> 注：如果手头扩展板的差分线序或正负极性不同，可先运行 `firmware/hdmi_test.py` 测试预设 `0 / 1 / 2 / 3`，确认后再同步修改 `firmware/hdmi_fb.py` 顶部的 `CLK_PIN / D0_PIN / D1_PIN / D2_PIN / INVERT_DIFF`。

---

## 目录结构

```text
pico2-hdmi-retro3d/
├── README.md
├── LICENSE
├── .gitignore
├── firmware/                  # 直接上传至 Pico 2 根目录 (/) 的 MicroPython 文件
│   ├── main.py                # 插电自动启动入口（1.5s Ctrl-C 缓冲 + 异常恢复）
│   ├── hdmi_fb.py             # 双核 640x480@60Hz HDMI 帧缓冲驱动（PIO0 + 9xDMA + Thumb-2）
│   ├── demo3d.py              # 6 场景 60 FPS 复古计算机与 3D 展示主程序
│   └── hdmi_test.py           # 硬件连通性诊断：EDID/DDC 读取 + 彩条测试卡
├── tools/
│   ├── deploy.ps1             # Windows PowerShell 一键上传并热重启脚本
│   └── render_screenshots.py  # 像素级 640x480 截图与 GIF 预览生成工具
└── docs/
    └── images/                # README 动图与 6 场景截图
```

---

## 快速开始

### 1. 环境准备
1. 为 Raspberry Pi Pico 2 刷入官方 **MicroPython (RP2350)** 固件（已验证 `v1.26.1` 及以上）。
2. 插上 HDMI 扩展板并连接 HDMI 显示器，USB 连接电脑确认串口号（如 `COM5`）。

### 2. 一键上传（Windows PowerShell）

```powershell
# 上传全部固件文件（含 main.py 插电自启）并自动复位启动
.\tools\deploy.ps1 -Port COM5

# 如果不想启用上电自启（跳过 main.py）
.\tools\deploy.ps1 -Port COM5 -SkipAutoStart
```

也可以直接使用 `mpremote` 或 Thonny 将 `firmware/` 目录下的 `.py` 文件复制到 Pico 2 根目录 `/` 后复位即可：

```bash
mpremote connect COM5 fs cp firmware/hdmi_fb.py firmware/demo3d.py firmware/hdmi_test.py firmware/main.py :
mpremote connect COM5 reset
```

### 3. 自定义标题与场景
- **修改顶部标题**：编辑 `firmware/demo3d.py` 中的 `_TITLE_STR = "Welcome to SZDIY!"`（按需在 `_TITLE_FONT5X7` 补充字符点阵），并调整 `_draw_title_v` 中的居中起始坐标与配色分割点。
- **锁定单个场景或调整轮播时长**：修改 `main.py` 中的调用参数，例如：
  ```python
  demo3d.run_demo(start_scene=0, scene_ms=15000)  # 每场景 15 秒
  ```
- **硬件/EDID 单独测试**：在 REPL 中运行 `import hdmi_test; hdmi_test.hdmi.start(0)` 输出 8 色彩条测试卡。

---

## 开发踩坑笔记（RP2350 + MicroPython）

本项目在纯 MicroPython 极限压榨 RP2350 硬件时踩过几个很有参考价值的底层坑，记录如下供后来者避坑：

1. **DVI 1.0 最小跳变与 TMDS 字符同步**：DVI 接收芯片依靠识别 **7 次跳变**的消隐控制字符（`CTL_00..11`）锁定 10-bit 字符边界。如果零偏置查表误选了 8 次跳变的编码（如 `0b10_01010101` 表示黑色），显示器会持续误判为控制符而黑屏；严格限定只用 Stage-1 最小跳变（≤ 5 次跳变）的零偏置符号即可稳定秒亮。
2. **Core 1 `@micropython.asm_thumb` 寄存器保护**：MicroPython 内联汇编序言/尾声仅自动保存 `r4–r7`，若在线程函数里修改 `r8–r11` 会导致退出时 HardFault；严格将工作状态限定在 `r0–r7` + 配置结构体即可安全启停。
3. **MicroPython RP2350 `@micropython.viper` 注意事项**：
   - 不要在 `@micropython.viper` 中写 Python 链式比较（如 `0 <= x < 160`），需拆分为 `x >= 0 and x < 160`；
   - 保持 viper 函数参数 ≤ 4 个（多参数通过预分配 `array('i')` 传入）；
   - 大块 `ptr32` 拷贝优先用 `@micropython.asm_thumb` 替代 viper 双指针循环；
   - Core 1 运行期间避免 Core 0 触发自动 GC：渲染循环内严格 0 字节堆分配 + `gc.disable()`。

---

## License

[GNU General Public License v3.0 (GPL-3.0)](LICENSE) — Free Software, made with love for **SZDIY Community**.
