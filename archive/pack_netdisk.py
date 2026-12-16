#!/usr/bin/env python3
"""网盘交付打包:每批一个序号文件夹,最终8个文件:前景SVG+前景4K+背景4Kx3+完整图4Kx3。"""
import os, sys, glob, shutil
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
PACK = os.path.join(ROOT, "网盘交付")

def pack(batch_dir):
    name = os.path.basename(batch_dir).split("-", 1)[1]
    dest = os.path.join(PACK, name)
    os.makedirs(dest, exist_ok=True)
    fg = glob.glob(os.path.join(batch_dir, "foreground-transparent-*.png"))[0]
    fgsvg = glob.glob(os.path.join(batch_dir, "foreground-transparent-*.svg"))
    bgs = sorted(glob.glob(os.path.join(batch_dir, "background-*-1440x2560.png")))
    prevs = sorted(glob.glob(os.path.join(batch_dir, "preview", "preview-*.png")))
    # 分层
    shutil.copy(fg, os.path.join(dest, "前景-透明层.png"))
    if fgsvg:
        shutil.copy(fgsvg[0], os.path.join(dest, "前景-透明层.svg"))
    for i, b in enumerate(bgs, 1):
        shutil.copy(b, os.path.join(dest, f"背景{i}.png"))
    # 2K 完整图(1440x2560)+ 4K 完整图(2160x3840,前景矢量重渲染优先,这里用高质量放大)
    for i, p in enumerate(prevs, 1):
        shutil.copy(p, os.path.join(dest, f"完整图-背景{i}-2K.png"))
        im = Image.open(p).convert("RGB")
        im.resize((2160, 3840), Image.LANCZOS).save(
            os.path.join(dest, f"完整图-背景{i}-4K.png"))
    # 4K 分层前景放大(透明)
    fgim = Image.open(fg).convert("RGBA")
    fgim.resize((2160, 3840), Image.LANCZOS).save(os.path.join(dest, "前景-透明层-4K.png"))
    for i, b in enumerate(bgs, 1):
        Image.open(b).convert("RGB").resize((2160, 3840), Image.LANCZOS).save(
            os.path.join(dest, f"背景{i}-4K.png"))
    print("packed", dest, os.listdir(dest))

if __name__ == "__main__":
    targets = sys.argv[1:] or [
        "20261214-粉色小熊棕色渐变爱心圣诞",
        "20261214-圣诞树三花猫狸花猫咖色围巾圣诞袜",
        "20261214-小狗新年",
    ]
    for t in targets:
        pack(os.path.join(OUT, t))
