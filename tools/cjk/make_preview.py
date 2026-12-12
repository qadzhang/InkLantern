#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_preview.py — 生成字体渲染预览图（所见即相机所得）

WHAT : 直接读取 data/fonts/ 下的真实字库（cjk.rbf + 基础 RBF 字体），按
       src/rbf_font.c 的同一套规则渲染几行典型界面文字，输出 PNG。
WHY  : 交付物 dist/字体渲染预览.png 需要在字库或渲染规则变化后重出；
       用与固件一致的算法重画，比截图更能说明点阵质量与中英文混排效果。
HOW  : - CJK 字形：24px 原生点阵，按基础字体高度最近邻缩放
           （列映射 dx*sw/tw，行映射 dy*sh/th，与 cjk_draw_glyph 相同）；
         - ASCII 与 ML 符号（° ± × 这类映射到 SYM_* 的字符）：取基础字体
           term12 / argnor23 / argnor32 的原始位图。
用法 : python3 tools/cjk/make_preview.py
       输出 tools/cjk/preview.png（已 gitignore），交付时拷贝到 dist/。
"""
import os
import struct
import sys

from PIL import Image

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FONTS = os.path.join(REPO, "data", "fonts")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview.png")

# 与 src/rbf_font.c::unicode_to_rbf_symbol 及 src/bmp.h 的 SYM_* 保持一致
SYM = {0x00B0: 0x83, 0x00B5: 0x84, 0x00B1: 0x85, 0x00D7: 0x88,
       0x2026: 0x7F, 0x221E: 0x8B, 0x26A0: 0x8C}


def load_cjk():
    b = open(os.path.join(FONTS, "cjk.rbf"), "rb").read()
    magic, height, wbytes, count, ioff, goff = struct.unpack_from("<IHHIII", b, 0)
    assert magic == 0x314B4A43, "cjk.rbf 魔数不对"
    index = struct.unpack_from("<%dH" % count, b, ioff)
    return dict(h=height, wb=wbytes, index={cp: i for i, cp in enumerate(index)}, data=b, goff=goff)


def load_rbf(name):
    b = open(os.path.join(FONTS, name + ".rbf"), "rb").read()
    csize, points, height, maxw, first, last, unk, wmap, cmap = struct.unpack_from("<9i", b, 72)
    widths = b[wmap:wmap + (last - first + 1)]
    return dict(h=height, first=first, last=last, csize=csize, w=widths, data=b, cmap=cmap,
                stride=8 * csize // height)


def cjk_pixel(cjk, cp, dx, dy, tw):
    """缩放后的第 (dx,dy) 个像素是否点亮"""
    idx = cjk["index"].get(cp)
    if idx is None:
        return None
    sh, swb = cjk["h"], cjk["wb"]
    sw = swb * 8
    sx = dx * sw // tw
    sy = dy * sh // tw
    off = cjk["goff"] + idx * sh * swb + sy * swb + (sx >> 3)
    return bool(cjk["data"][off] & (1 << (sx & 7)))


def base_pixel(f, code, xx, yy):
    off = f["cmap"] + (code - f["first"]) * f["csize"] + yy * f["stride"] // 8 + (xx >> 3)
    return bool(f["data"][off] & (1 << (xx & 7)))


def draw_text(canvas, f, cjk, x, y, text):
    """按 rbf_font.c 的规则画一行：ASCII/符号走基础字体，CJK 按字高缩放"""
    for ch in text:
        cp = ord(ch)
        code = SYM.get(cp, cp if cp < 0x80 else None)
        if code is not None or cp not in cjk["index"]:
            # 单字节：ASCII、ML 符号；字库里没有的字符按固件行为画 '?'
            if code is None or code > f["last"]:
                code = ord("?")
            w = f["w"][code - f["first"]]
            for yy in range(f["h"]):
                for xx in range(w):
                    if base_pixel(f, code, xx, yy):
                        canvas.putpixel((x + xx, y + yy), 1)
            x += w
        else:                                   # CJK：方形字面，步进 = 基础字体高度
            tw = min(f["h"], 64)
            for dy in range(tw):
                for dx in range(tw):
                    if cjk_pixel(cjk, cp, dx, dy, tw):
                        canvas.putpixel((x + dx, y + dy), 1)
            x += tw
    return x


def main():
    cjk = load_cjk()
    term12, sans23, sans32 = load_rbf("term12"), load_rbf("argnor23"), load_rbf("argnor32")
    rows = [
        (sans23, "音频  曝光  叠加  视频  拍摄  对焦  调试  设置  模块  帮助"),
        (sans23, "全局绘制 开   帧率覆盖 23.976（默认 25）   曝光补偿 ±0.0 EV"),
        (sans23, "ISO 100   f/2.8   1/50   25°C   12×"),
        (term12, "剩余内存 已用 400MB，保留 100MB   RAW 视频   30分钟定时器"),
        (sans32, "对焦  调试  设置"),
    ]
    pad = 12
    height = 60 + sum(f["h"] + pad for f, _ in rows)
    canvas = Image.new("1", (720, height), 0)

    # 标题用 term12 自绘，说明这张图的来源；按字宽自动折行
    title = ("InkLantern font preview. CJK glyphs: cjk.rbf, 24px native, scaled to the base font height "
             "(rows below: 23, 23, 23, 12 and 32 px). Latin text and symbols: stock RBF fonts.")
    space = term12["w"][ord(" ") - term12["first"]]
    max_chars = (720 - 24) // space
    line, y = "", 6
    for word in title.split(" "):
        if len(line) + len(word) + 1 > max_chars:
            draw_text(canvas, term12, cjk, 12, y, line); line = ""; y += term12["h"] + 2
        line = (line + " " + word).strip()
    if line:
        draw_text(canvas, term12, cjk, 12, y, line); y += term12["h"] + 2
    top = y + 8
    for f, text in rows:
        draw_text(canvas, f, cjk, 12, top, text)
        top += f["h"] + pad

    # 放大 2 倍输出，便于在电脑上看清点阵
    canvas = canvas.resize((canvas.width * 2, canvas.height * 2), Image.NEAREST).convert("RGB")
    canvas.save(OUT)
    print("预览图:", OUT, canvas.size)


if __name__ == "__main__":
    sys.exit(main())
