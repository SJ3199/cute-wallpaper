#!/usr/bin/env python3
"""平铺矢量分层壁纸工作流引擎 v2。

规格(2026-12-13 用户纠正后):
- 完整一张 1440x2560(9:16)竖版壁纸,图案在整张画布自由排布,不是无缝四方连图、不平铺重复。
- 尽可能手绘感:轮廓线逐段变粗细(提按)、线条带抖动、胡须等线条收尖,禁止粗细一致的描边。
- 分层输出:1 张顶层透明前景 + 3 张底部背景,各自单独输出 PNG+SVG;另附合成预览图供查看/发布。
输入 brief.json(分析 Agent 提炼)或 --theme 主题词自动生成。
依赖:Python 标准库 + cairosvg(或 resvg)+ Pillow/numpy(质检/总览)。
"""
import argparse, json, math, os, random, subprocess
from datetime import date

W, H = 1440, 2560
STROKE_WIDTHS = []  # 记录实际用到的线宽,质检证明粗细有变化

# ---------------- 手绘线条:逐段变宽 + 抖动 ----------------
def _wobble(pts, rng, amp=3.0):
    return [(x + rng.uniform(-amp, amp), y + rng.uniform(-amp, amp)) for x, y in pts]


def _catmull(pts, closed=True, per=4):
    pts = list(pts)
    ext = ([pts[-1]] + pts + [pts[0], pts[1]]) if closed else ([pts[0]] + pts + [pts[-1], pts[-1]])
    out = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for j in range(per):
            t = j / per; t2, t3 = t * t, t * t * t
            out.append((0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3),
                        0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)))
    if closed:
        out.append(out[0])
    else:
        out.append(pts[-1])
    return out


def _path_d(pts):
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"


def hand_shape(pts, fill, stroke, rng, base_w=7.0, closed=True, sketch=True):
    """填充 + 手绘轮廓:轮廓逐段绘制,线宽随提按变化(0.55x~1.45x),带轻微抖动;
    部分轮廓叠一条淡淡的复线,模拟手绘描线。"""
    pts = _wobble(pts, rng, 1.3)
    sampled = _catmull(pts, closed=closed, per=4)
    s = [f'<path d="{_path_d(sampled)}" fill="{fill}"/>']
    phase = rng.uniform(0, 6.28)
    n = len(sampled) - 1
    for i in range(n):
        x1, y1 = sampled[i]; x2, y2 = sampled[i + 1]
        press = 1.0 + 0.24 * math.sin(phase + i / max(n, 1) * 6.0) + rng.uniform(-0.06, 0.06)
        w = max(2.6, base_w * press)
        STROKE_WIDTHS.append(round(w, 1))
        s.append(f'<path d="M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}" fill="none" stroke="{stroke}" '
                 f'stroke-width="{w:.1f}" stroke-linecap="round"/>')
        if sketch and rng.random() < 0.0:  # 复线
            ox, oy = rng.uniform(-4, 4), rng.uniform(-4, 4)
            s.append(f'<path d="M{x1+ox:.1f},{y1+oy:.1f} L{x2+ox:.1f},{y2+oy:.1f}" fill="none" '
                     f'stroke="{stroke}" stroke-width="{w*0.45:.1f}" stroke-linecap="round" opacity="0.35"/>')
    return "".join(s)


def hand_line(pts, color, rng, base_w=5.0):
    """手绘线条(嘴/闭眼等):逐段变宽。"""
    sampled = _catmull(_wobble(pts, rng, 1.6), closed=False, per=4)
    s, n = [], len(sampled) - 1
    for i in range(n):
        x1, y1 = sampled[i]; x2, y2 = sampled[i + 1]
        w = max(2.2, base_w * (0.7 + 0.55 * math.sin(i / max(n, 1) * 3.14)) + rng.uniform(-0.6, 0.6))
        STROKE_WIDTHS.append(round(w, 1))
        s.append(f'<path d="M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}" fill="none" stroke="{color}" '
                 f'stroke-width="{w:.1f}" stroke-linecap="round"/>')
    return "".join(s)


def tapered_line(x1, y1, x2, y2, color, rng, w0=5.5):
    """圆润笔触:圆头收尾的弧线,禁止尖锐笔触(定稿规则)。"""
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2 + rng.uniform(-4, 4)
    return (f'<path d="M {x1:.1f} {y1:.1f} Q {mx:.1f} {my:.1f} {x2:.1f} {y2:.1f}" '
            f'fill="none" stroke="{color}" stroke-width="{w0:.1f}" stroke-linecap="round"/>')


def ellipse_pts(cx, cy, rx, ry, rot=0, n=14):
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        r = math.radians(rot)
        pts.append((cx + x * math.cos(r) - y * math.sin(r), cy + x * math.sin(r) + y * math.cos(r)))
    return pts

PALETTES = {
    "newyear": {
        "fills": ["#FFF6E8", "#F6DCE2", "#F7E3C3", "#E4EAD8", "#FFFBF2", "#F6E3D8", "#EEF0EA", "#F2D8C8"],
        "strokes": ["#C48A7C", "#B98A6E", "#C49A72", "#8AA87C", "#C4BCAE", "#B98A7C", "#A8B4C4", "#C48A7C"],
        "accent": ["#D98A7C", "#E3B34E", "#A8BC96", "#E8A9B8", "#F2C49B"],
        "bg_base": "#FFF3E2", "blobs": ["#F6C8B8", "#FBE3B8", "#E8D8C8", "#F2D8DC"],
        "warm_blobs": ["#E8A08A", "#F2C49B", "#D98A7C", "#E8B88A"], "dark": "#6E3A34",
    },
    "autumn": {  # 秋日小猫(参考批同类)
        "fills": ["#EDEEF2", "#F2B8C6", "#F7E3C3", "#F0CBA6", "#9A8448", "#FFFFFF", "#FFF0B8", "#B9B77E"],
        "strokes": ["#4E7D3A", "#8A5A44", "#D99A4E", "#B98A5E", "#7A4A2E", "#B9BDC4", "#F2B879", "#5E4630"],
        "accent": ["#E39A5A", "#B07A4A", "#4E7D3A", "#D98A4A", "#C9C6F2"],
        "bg_base": "#FFFDF8", "blobs": ["#F6D9C8", "#DCE8D2", "#F9E3D8", "#E4E9D8", "#F6D3DC", "#EFE3CE"],
        "warm_blobs": ["#F2B98A", "#EFA9A0", "#C99B72", "#F2C49B", "#E8A87C"], "dark": "#3E4A3A",
    },
    "christmas": {
        "fills": ["#FFF6E8", "#F2C4CE", "#F7E3C3", "#D8DFC0", "#FFFFFF", "#F6D8C8", "#EDEEF2", "#CBD2B4"],
        "strokes": ["#A84A44", "#8A5A44", "#B07A3A", "#4E7D3A", "#B9BDC4", "#A84A44", "#4E7D3A", "#5E4630"],
        "accent": ["#C45A52", "#4E7D3A", "#D9A441", "#E39A5A", "#8FAE7E"],
        "bg_base": "#FFFDF6", "blobs": ["#F6D9D2", "#DCE8D2", "#F9E8D8", "#E2EBD8", "#F6D3DC", "#EFE3CE"],
        "warm_blobs": ["#E8A09A", "#C98A72", "#A8BC96", "#F2C49B", "#D98A7C"], "dark": "#2E4638",
    },
    "birthday": {
        "fills": ["#FDE3EC", "#FFF0B8", "#DDEBF7", "#E4F0DC", "#FFFFFF", "#F7E3C3", "#EDE4F7", "#FDE8D8"],
        "strokes": ["#D98CA6", "#D9A441", "#7FA8C9", "#6E9A54", "#B9BDC4", "#D99A4E", "#9A86C4", "#D98A6A"],
        "accent": ["#EFA9C0", "#F2C94C", "#8FC1E9", "#A8C686", "#C9A8E0"],
        "bg_base": "#FFFDFB", "blobs": ["#FBE3EE", "#FFF3D2", "#E1EFFA", "#EAF3E0", "#F3E8FA", "#FDE8D8"],
        "warm_blobs": ["#F6C3D8", "#F2D492", "#A9CFEA", "#BFD8A8", "#D8BFEA"], "dark": "#4A3E5E",
    },
    "winter": {
        "fills": ["#FFFFFF", "#E4EEF7", "#F2E8F0", "#DCE8F2", "#FFF6E8", "#E8F0E4", "#FDECEC", "#EDEEF2"],
        "strokes": ["#9AB4C9", "#7FA0B8", "#B08CA6", "#6E90AC", "#C4A87C", "#7E9A72", "#C48A8A", "#8A94A6"],
        "accent": ["#A9C6DE", "#C9DCEC", "#E8B4C4", "#D9C49A", "#9AB89A"],
        "bg_base": "#FBFDFF", "blobs": ["#E1EFFA", "#F3E8F2", "#EAF3E0", "#FFF3D2", "#E4EEF7", "#FDE8EC"],
        "warm_blobs": ["#B9D2E8", "#D8C4DE", "#A9C6B9", "#F2D8B9", "#C4D8EA"], "dark": "#2E3E52",
    },
    "spring": {
        "fills": ["#FDE8F0", "#FFF6D8", "#E4F2DC", "#FFFFFF", "#FDEBD8", "#E8F0FA", "#F7E3C3", "#EDE4F7"],
        "strokes": ["#D98CA6", "#D9B441", "#6E9A54", "#B9BDC4", "#D99A6A", "#7FA8C9", "#B98A5E", "#9A86C4"],
        "accent": ["#F2A9C4", "#F2D492", "#A8C686", "#8FC1E9", "#E39A5A"],
        "bg_base": "#FFFDF8", "blobs": ["#FBE3EE", "#FFF3D2", "#EAF3E0", "#E1EFFA", "#FDE8D8", "#F3E8FA"],
        "warm_blobs": ["#F6C3D8", "#EAD492", "#BFD8A8", "#A9CFEA", "#F2C49B"], "dark": "#3E5244",
    },
}


def star_path(cx, cy, r, fill, rot=0):
    pts = []
    for i in range(10):
        ang = math.radians(rot - 90 + i * 36)
        rad = r * 0.92 if i % 2 == 0 else r * 0.52
        pts.append(f"{cx + rad*math.cos(ang):.1f},{cy + rad*math.sin(ang):.1f}")
    return (f'<polygon points="{" ".join(pts)}" fill="{fill}" stroke="{fill}" '
            f'stroke-width="{r*0.5:.1f}" stroke-linejoin="round"/>')



def filler_defs(pal):
    a = pal["accent"]
    snow = "".join(f'<path d="M0,-24 L0,24" stroke="{a[3]}" stroke-width="4.5" stroke-linecap="round" transform="rotate({r})"/>'
                   for r in (0, 60, 120))
    return f"""
<g id="el-star">{star_path(0,0,13,a[3])}</g>
<g id="el-star2">{star_path(0,0,11,a[1],rot=18)}</g>
<g id="el-bow"><path d="M0,0 L-24,-13 Q-32,0 -24,13 Z M0,0 L24,-13 Q32,0 24,13 Z" fill="none" stroke="{a[0]}" stroke-width="5" stroke-linejoin="round"/><path d="M-4,8 L-10,24 M4,8 L10,24" stroke="{a[0]}" stroke-width="4.5" stroke-linecap="round" fill="none"/></g>
<g id="el-fish"><path d="M-30,0 Q-8,-15 16,-6 L32,-16 Q28,0 32,16 L16,6 Q-8,15 -30,0 Z" fill="#C9C6F2"/><circle cx="-16" cy="-2" r="3" fill="#8F8BC9"/></g>
<g id="el-tree"><path d="M0,-38 L24,-4 L12,-4 L30,24 L-30,24 L-12,-4 L-24,-4 Z" fill="{a[1]}" stroke="{a[1]}" stroke-width="5" stroke-linejoin="round"/><rect x="-6" y="24" width="12" height="14" rx="3" fill="#8A5A44"/>{star_path(0,-44,9,"#D9A441")}<circle cx="-12" cy="8" r="4.5" fill="{a[0]}"/><circle cx="13" cy="14" r="4.5" fill="#D9A441"/></g>
<g id="el-gift"><rect x="-24" y="-8" width="48" height="38" rx="5" fill="{a[0]}"/><rect x="-28" y="-20" width="56" height="14" rx="5" fill="{a[2]}"/><path d="M0,-20 L0,30" stroke="#FFF6E8" stroke-width="8"/><path d="M0,-20 Q-20,-38 -24,-26 Q-26,-16 0,-20 Q20,-38 24,-26 Q26,-16 0,-20" fill="none" stroke="{a[2]}" stroke-width="5"/></g>
<g id="el-snowflake">{snow}<circle r="4" fill="{a[3]}"/></g>
<g id="el-candy"><path d="M10,30 L10,-14 Q10,-30 -4,-30 Q-18,-30 -18,-16" fill="none" stroke="#FFFFFF" stroke-width="13" stroke-linecap="round"/><path d="M10,30 L10,-14 Q10,-30 -4,-30 Q-18,-30 -18,-16" fill="none" stroke="{a[0]}" stroke-width="13" stroke-linecap="round" stroke-dasharray="9 13"/></g>
<g id="el-cake"><rect x="-30" y="2" width="60" height="30" rx="6" fill="#FFF3E2" stroke="{a[0]}" stroke-width="4.5"/><path d="M-30,8 Q-18,20 -8,9 Q2,20 12,9 Q22,19 30,8 L30,2 L-30,2 Z" fill="{a[0]}"/><rect x="-4" y="-26" width="8" height="24" rx="3" fill="{a[3]}"/><ellipse cx="0" cy="-33" rx="6" ry="9" fill="#F2C94C"/></g>
<g id="el-balloon"><ellipse cx="0" cy="-14" rx="24" ry="30" fill="{a[0]}"/><path d="M0,16 L-5,24 L5,24 Z" fill="{a[0]}"/><path d="M0,24 Q-8,36 0,48" fill="none" stroke="{a[1]}" stroke-width="3.5"/><ellipse cx="-9" cy="-26" rx="7" ry="12" fill="#FFFFFF" opacity="0.45"/></g>
<g id="el-leaf"><path d="M0,-26 Q24,-8 16,18 Q8,34 -6,30 Q-22,12 -12,-10 Q-6,-22 0,-26 Z" fill="none" stroke="{a[3]}" stroke-width="4.5"/><path d="M-4,26 Q2,0 4,-20" fill="none" stroke="{a[3]}" stroke-width="3.5" stroke-linecap="round"/></g>
<g id="el-sprig"><path d="M0,42 Q2,10 -2,-34 M0,14 Q-18,4 -26,-12 M1,2 Q18,-6 24,-22" fill="none" stroke="#A67C52" stroke-width="4" stroke-linecap="round"/><g fill="{a[3]}"><circle cx="-4" cy="-40" r="9"/><circle cx="14" cy="-30" r="8"/><circle cx="-28" cy="-18" r="8"/><circle cx="27" cy="-28" r="8"/></g></g>
<g id="el-flower"><g fill="#F6C3D8"><circle cx="-14" cy="0" r="10"/><circle cx="0" cy="-13" r="10"/><circle cx="14" cy="0" r="10"/><circle cx="-8" cy="12" r="10"/><circle cx="9" cy="12" r="10"/></g><circle r="7" fill="#F2D492"/></g>
<g id="el-butterfly"><path d="M0,0 Q-24,-22 -28,-5 Q-30,11 -6,9 M0,0 Q24,-22 28,-5 Q30,11 6,9" fill="none" stroke="{a[1]}" stroke-width="4.5"/><path d="M0,-9 L0,15" stroke="{a[1]}" stroke-width="4.5" stroke-linecap="round"/></g>
<g id="el-bone"><path d="M-22,-8 a9,9 0 1,1 6,-13 L16,8 a9,9 0 1,1 13,6 a9,9 0 1,1 -6,13 L-16,-8 a9,9 0 1,1 -13,-6 Z" fill="#FFF6E8" stroke="#D9C4A8" stroke-width="4" transform="rotate(-18)"/></g>
<g id="el-paw"><ellipse cx="0" cy="10" rx="16" ry="13" fill="{a[3]}"/><circle cx="-20" cy="-6" r="7.5" fill="{a[3]}"/><circle cx="-7" cy="-14" r="7.5" fill="{a[3]}"/><circle cx="7" cy="-14" r="7.5" fill="{a[3]}"/><circle cx="20" cy="-6" r="7.5" fill="{a[3]}"/></g>
<g id="el-roundtree"><path d="M0,30 L0,10" stroke="#8A5A44" stroke-width="7" stroke-linecap="round"/><circle cx="-17" cy="-4" r="18" fill="{a[3]}"/><circle cx="17" cy="-7" r="19" fill="{a[0]}"/><circle cx="0" cy="-24" r="20" fill="{a[3]}" opacity="0.85"/></g>
<g id="el-dots"><circle cx="-13" cy="0" r="4" fill="{a[0]}"/><circle cx="1" cy="-9" r="3.5" fill="{a[2]}"/><circle cx="14" cy="4" r="4" fill="{a[3]}"/></g>
"""



# ---------------- 关键词 -> 自动 brief ----------------
KEYWORD_RULES = [
    (["新年", "春节", "过年"], {"palette": "newyear", "accessories": ["scarf", "bow", "star", "scarf", "holly", "bow", "star", "scarf"],
                "fillers": ["firework", "tangerine", "star", "bow", "heart", "paw", "glint", "ribbon", "sparkle"]}),
    (["圣诞"], {"palette": "christmas", "accessories": ["santa", "holly", "bow", "santa", "star", "holly", "santa", "bow"],
                "fillers": ["pawprint", "musicnote", "peachheart", "pudding_s", "lolli_s", "pawprint", "musicnote", "peachheart", "pudding_s", "lolli_s"]}),
    (["生日"], {"palette": "birthday", "accessories": ["birthday", "birthday", "bow", "birthday", "star", "birthday", "bow", "birthday"],
                "fillers": ["cake", "balloon", "star", "gift", "bow", "dots", "flower", "balloon"]}),
    (["冬天", "冬日", "雪"], {"palette": "winter", "accessories": ["scarf", "bow", "scarf", "star", "scarf", "holly", "scarf", "bow"],
                      "fillers": ["snowflake", "tree", "star", "bone", "bow", "paw", "heart", "snowflake"]}),
    (["春天", "樱花", "花"], {"palette": "spring", "accessories": ["flower", "bow", "flower", "star", "bow", "flower", "bow", "flower"],
                              "fillers": ["flower", "butterfly", "leaf", "star", "bow", "dots", "sprig", "flower"]}),
]
ANIMAL_KEYWORDS = [("小猫", "cat"), ("猫", "cat"), ("小狗", "dog"), ("狗", "dog"),
                   ("兔子", "rabbit"), ("兔", "rabbit"), ("小熊", "bear"), ("熊", "bear")]
FACES = ["happy", "o", "sleepy", "tongue", "happy", "glasses", "o", "happy"]


def auto_brief(theme, keywords=None):
    text = theme + " " + " ".join(keywords or [])
    rule = {"palette": "autumn",
            "accessories": ["bow", "star", "bow", "none", "hearts", "party", "star", "bow"],
            "fillers": ["star", "bow", "fish", "roundtree", "leaf", "sprig", "flower", "dots"]}
    for keys, r in KEYWORD_RULES:
        if any(k in text for k in keys):
            rule = r
            break
    animals = []
    for kw, kind in ANIMAL_KEYWORDS:
        if kw in text and kind not in animals:
            animals.append(kind)
    if not animals:
        animals = ["cat"]
    pal = PALETTES[rule["palette"]]
    motifs = [{"type": animals[i % len(animals)], "fill": pal["fills"][i], "stroke": pal["strokes"][i],
               "accessory": rule["accessories"][i], "face": FACES[i],
               "ear": ["#A67C52", "#8A5A44", "#C49A72", "#6E4E34"][i % 4]} for i in range(8)]
    scene = None  # v3:满屏猫头为默认设计,不做场景构图
    _fillers = rule["fillers"]
    if "布偶" in text:
        _fillers = ["musicnote","pawprint","peachheart","pudding_s","lolli_s","musicnote","pawprint","peachheart","pudding_s","lolli_s"]
    if "狐狸" in text:
        _fillers = ["apple_s","coffee_s","spark4","apple_s","coffee_s","spark4","apple_s","coffee_s","spark4","apple_s"]
    if "晚餐" in text:
        _fillers = ["musicnote","spoon","fork","tree_s","stocking_s","vinyl_s","musicnote","spoon","fork","tree_s"]
    if "草莓" in text:
        _fillers = ["straw_s","candy_s","clip_s","straw_s","candy_s","clip_s","straw_s","candy_s","clip_s","straw_s"]
    if "雪纳瑞" in text:
        _fillers = ["greyheart_s","yellowstar_s","greyheart_s","yellowstar_s","tree_s","greyheart_s","yellowstar_s","stocking_s","greyheart_s","yellowstar_s"]
    if "小猪" in text:
        _fillers = ["pinkheart_s","tree_s","stocking_s","star_s","pinkheart_s","tree_s","stocking_s","star_s","pinkheart_s","brownheart_s"]
    if "画画" in text:
        _fillers = ["brush_s","paint_s","pinkheart_s","star_s","brush_s","paint_s","brownheart_s","star_s","brush_s","paint_s"]
    if "哈巴" in text:
        _fillers = ["earphone","coffeecup","pinkheart_s","brownheart_s","tree_s","earphone","coffeecup","pinkheart_s","brownheart_s","stocking_s"]
    return {"theme": theme, "keywords": keywords or [theme], "palette": rule["palette"], "scene": scene,
            "main_motifs": motifs, "fillers": _fillers,
            "backgrounds": ["theme-soft", "theme-warm", "theme-pattern"],  # 3 张主题背景,无纯白,每套重画
            "calico": "小花猫" in text, "animal": animals[0],
            "canvas": [W, H], "main_count": 28, "seed": abs(hash(theme)) % 100000}


# ---------------- 配饰与表情(手绘版) ----------------
def accessory_svg(name, pal, rng):
    a = pal["accent"]
    if name == "santa":
        hat = [(-52, -42), (-38, -78), (-6, -94), (34, -96), (62, -78), (68, -58), (44, -64), (16, -54), (-20, -48)]
        return (hand_shape(hat, "#C45A52", "#A84A44", rng, 6)
                + hand_shape(ellipse_pts(2, -46, 58, 14), "#FFFFFF", "#E3D9CE", rng, 4.5)
                + hand_shape(ellipse_pts(70, -58, 15, 15), "#FFFFFF", "#E3D9CE", rng, 4.5))
    if name in ("birthday", "party"):
        cone = [(-24, -44), (-20, -70), (-8, -88), (6, -90), (18, -74), (26, -44), (2, -36)]
        return (hand_shape(cone, "#F7E3A8", a[0], rng, 6)
                + hand_line([(-15, -64), (2, -58), (18, -63)], "#FFFFFF", rng, 6)
                + hand_shape(ellipse_pts(2, -94, 12, 12), a[0], a[0], rng, 4))
    if name == "bow":
        left = [(0, 0), (-22, -13), (-29, 0), (-22, 13)]
        right = [(0, 0), (22, -13), (29, 0), (22, 13)]
        return (f'<g transform="translate(-44 -58) rotate(-14)">'
                + hand_shape(left, a[0], a[0], rng, 4) + hand_shape(right, a[0], a[0], rng, 4)
                + hand_shape(ellipse_pts(0, 0, 7, 7), "#FFFFFF", a[0], rng, 3.5) + "</g>")
    if name == "star":
        return star_path(8, -56, 19, "#D9A441", rot=rng.uniform(-14, 20))
    if name == "flower":
        petals = "".join(hand_shape(ellipse_pts(15 * math.cos(math.radians(i * 72 + 10)),
                                                -60 + 15 * math.sin(math.radians(i * 72 + 10)), 12, 12),
                                    "#F6C3D8", "#E5A3BE", rng, 3.5) for i in range(5))
        return petals + hand_shape(ellipse_pts(0, -60, 8, 8), "#F2D492", "#D9B441", rng, 3.5)
    if name == "scarf":
        band = [(-60, 36), (-24, 50), (24, 50), (60, 34), (56, 58), (20, 72), (-24, 72), (-56, 58)]
        tail = [(32, 54), (54, 48), (64, 90), (44, 96)]
        return hand_shape(band, a[0], a[0], rng, 4.5) + hand_shape(tail, a[0], a[0], rng, 4.5)
    if name == "hearts":
        def heart(cx):
            return [(cx, -34), (cx - 14, -46), (cx - 15, -58), (cx - 6, -64), (cx, -56),
                    (cx + 6, -64), (cx + 15, -58), (cx + 14, -46)]
        return hand_shape(heart(-42), "#5E4630", "#5E4630", rng, 3.5) + \
            hand_shape(heart(40), "#5E4630", "#5E4630", rng, 3.5)
    return ""


def face_svg(face, rng, eye="#5A4632", muzzle=False):
    s = []
    if muzzle:
        s.append(hand_shape(ellipse_pts(0, 27, 31, 22), "#FFF8EE", "#E8D8C4", rng, 3.5, sketch=False))
        s.append(hand_shape(ellipse_pts(0, 16, 11, 8), "#5A4632", "#5A4632", rng, 3, sketch=False))
    if face == "glasses":
        for cx in (-27, 27):
            s.append(hand_shape(ellipse_pts(cx, 2, 18, 18), "none", "#EFA9C0", rng, 5, sketch=False)
                     .replace('fill="none"', 'fill="none" fill-opacity="0"'))
            s.append(f'<circle cx="{cx}" cy="2" r="4.6" fill="{eye}"/>')
        s.append(hand_line([(-9, 0), (0, -4), (9, 0)], "#EFA9C0", rng, 4.5))
    elif face == "sleepy":
        s.append(hand_line([(-37, -1), (-26, 7), (-15, -1)], eye, rng, 5))
        s.append(hand_line([(15, -1), (26, 7), (37, -1)], eye, rng, 5))
    else:
        s.append(f'<ellipse cx="-25" cy="1" rx="5.2" ry="6" fill="{eye}"/>'
                 f'<ellipse cx="25" cy="1" rx="5.2" ry="6" fill="{eye}"/>')
    if muzzle:
        s.append(hand_line([(0, 24), (-2, 31), (-9, 34)], eye, rng, 4))
        s.append(hand_line([(0, 24), (2, 31), (9, 34)], eye, rng, 4))
    elif face == "o":
        loop = ellipse_pts(0, 21, 6.5, 7.5, n=10)
        s.append(hand_line(loop + [loop[0]], eye, rng, 4.5))
    elif face == "tongue":
        s.append(hand_shape([(-8, 16), (0, 22), (8, 16), (6, 31), (0, 34), (-6, 31)],
                            "#F6B8C4", "#D98CA6", rng, 3.5, sketch=False))
    else:
        s.append(hand_line([(-10, 16), (-5, 23), (0, 17), (5, 23), (10, 16)], eye, rng, 4.5))
    s.append(f'<ellipse cx="-45" cy="23" rx="12" ry="7.5" fill="#F2A9B8" opacity="0.6"/>'
             f'<ellipse cx="45" cy="23" rx="12" ry="7.5" fill="#F2A9B8" opacity="0.6"/>')
    return "".join(s)


CAT_PTS = [(-40, -66), (-52, -52), (-66, -30), (-74, 2), (-66, 34), (-42, 54), (-12, 63),
           (22, 62), (50, 50), (68, 26), (72, -6), (62, -34), (48, -54), (36, -66), (14, -55), (-16, -54), (-30, -58)]
ROUND_PTS = [(-64, 16), (-66, -22), (-44, -48), (-12, -60), (24, -58), (52, -42),
             (66, -12), (62, 28), (38, 54), (0, 62), (-40, 52)]


def motif_svg(spec, pal, rng):
    """一只主角的完整手绘 SVG(每个实例独立绘制,线条抖动各不相同,不复用同一图形)。"""
    fill, stroke = spec["fill"], spec["stroke"]
    kind, face, acc = spec["type"], spec.get("face", "happy"), spec.get("accessory", "none")
    s = []
    if kind == "cat":
        s.append(hand_shape(CAT_PTS, fill, stroke, rng, 7.5))
        for y, dy in [(-2, -7), (10, 1), (22, 10)]:
            s.append(tapered_line(-56, y, -96, y + dy, stroke, rng))
            s.append(tapered_line(56, y, 96, y + dy, stroke, rng))
        s.append(face_svg(face, rng))
    elif kind == "dog":
        ear = spec.get("ear", "#A67C52")
        s.append(hand_shape(ellipse_pts(-68, -4, 25, 50, rot=13), ear, ear, rng, 5))
        s.append(hand_shape(ellipse_pts(68, -4, 25, 50, rot=-13), ear, ear, rng, 5))
        s.append(hand_shape(ROUND_PTS, fill, stroke, rng, 7.5))
        s.append(face_svg(face, rng, muzzle=True))
    elif kind == "rabbit":
        for cx, rot in [(-34, -9), (34, 9)]:
            s.append(hand_shape(ellipse_pts(cx, -94, 18, 54, rot=rot), fill, stroke, rng, 6))
            s.append(hand_shape(ellipse_pts(cx, -94, 8.5, 37, rot=rot), "#F6C3D8", "#E5A3BE", rng, 3.5, sketch=False))
        s.append(hand_shape(ROUND_PTS, fill, stroke, rng, 7.5))
        s.append(face_svg(face, rng))
    elif kind == "bear":
        for cx in (-52, 52):
            s.append(hand_shape(ellipse_pts(cx, -50, 25, 25), fill, stroke, rng, 6))
            s.append(hand_shape(ellipse_pts(cx, -50, 11, 11), "#F2D8C4", "#D9B89A", rng, 3.5, sketch=False))
        s.append(hand_shape(ROUND_PTS, fill, stroke, rng, 7.5))
        s.append(face_svg(face, rng, muzzle=True))
    s.append(accessory_svg(acc, pal, rng))
    return "".join(s)


# ---------------- 整张画布自由排布(不平铺、不重复) ----------------
def expand_motifs(brief, pal, rng):
    """把 brief 的 8 个母题池扩成 main_count 个互不相同的实例(颜色/配饰/表情组合不重复)。"""
    pool, count = brief["main_motifs"], brief.get("main_count", 28)
    combos, out, guard = set(), [], 0
    while len(out) < count and guard < 500:
        guard += 1
        base = dict(pool[len(out) % len(pool)])
        i = len(out)
        if i >= len(pool):  # 超出母题池后轮换颜色与配饰,保证每只不一样
            base["fill"] = pal["fills"][(i * 3 + 1) % len(pal["fills"])]
            base["stroke"] = pal["strokes"][(i * 3 + 1) % len(pal["strokes"])]
            accs = [m.get("accessory", "none") for m in pool]
            base["accessory"] = accs[(i * 5 + 2) % len(accs)]
            base["face"] = FACES[(i * 3) % len(FACES)]
        key = (base["type"], base["fill"], base.get("accessory"), base.get("face"))
        if key in combos:
            base["face"] = FACES[(FACES.index(base.get("face", "happy")) + 1) % len(FACES)]
            key = (base["type"], base["fill"], base.get("accessory"), base["face"])
        combos.add(key)
        out.append(base)
    return out


def layout(brief, pal, seed):
    rng = random.Random(seed)
    specs = expand_motifs(brief, pal, rng)
    mains, placed = [], []
    for i, spec in enumerate(specs):
        scale = rng.uniform(1.45, 1.7) if i < 3 else rng.uniform(1.0, 1.35)  # 3 只大主角 + 其余大小错落
        if spec["type"] == "rabbit":
            scale *= 0.88
        radius = 102 * scale
        for _ in range(600):
            x = rng.uniform(60, W - 60); y = rng.uniform(90, H - 90)
            if all((x - px) ** 2 + (y - py) ** 2 > (radius + pr - 42) ** 2 for px, py, pr in placed):
                break
        placed.append((x, y, radius))
        mains.append({"spec": spec, "x": x, "y": y, "scale": scale,
                      "rot": rng.uniform(-9, 9) if i % 5 else rng.uniform(-17, 17), "radius": radius})
    fillers, fplaced = [], []
    names = brief["fillers"]
    tries = 0
    while len(fillers) < 110 and tries < 9000:
        tries += 1
        x = rng.uniform(26, W - 26); y = rng.uniform(26, H - 26)
        if any((x - px) ** 2 + (y - py) ** 2 < (pr + 34) ** 2 for px, py, pr in placed):
            continue
        if any((x - px) ** 2 + (y - py) ** 2 < 62 ** 2 for px, py in fplaced):
            continue
        fplaced.append((x, y))
        fillers.append({"name": names[len(fillers) % len(names)], "x": x, "y": y,
                        "scale": rng.uniform(0.85, 1.45), "rot": rng.uniform(-22, 22)})
    return mains, fillers, rng


def foreground_svg(brief, pal, mains, fillers, rng):
    parts = []
    for f in fillers:
        parts.append(f'<use href="#el-{f["name"]}" transform="translate({f["x"]:.0f} {f["y"]:.0f}) '
                     f'rotate({f["rot"]:.0f}) scale({f["scale"]:.2f})"/>')
    for m in mains:  # 每只单独手绘,抖动与线宽各不相同
        parts.append(f'<g transform="translate({m["x"]:.0f} {m["y"]:.0f}) rotate({m["rot"]:.1f}) '
                     f'scale({m["scale"]:.2f})">{motif_svg(m["spec"], pal, rng)}</g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
            f'<defs>{filler_defs(pal)}</defs>'
            f'<g id="layer-top-foreground-transparent">{"".join(parts)}</g></svg>')



# ---------------- 场景式构图:有主题思想的画面(非满屏母题) ----------------
# 例:「圣诞的小花猫」= 一只三花猫主角在圣诞树旁够挂饰 + 小猫钻礼物盒/玩彩球的故事画面。
CALICO = {"base": "#FFF8EE", "orange": "#E8A85C", "brown": "#9A6A4E", "line": "#8A5A44",
          "pink": "#F2A9B8", "red": "#C45A52", "green": "#5E8A5A", "green2": "#7FA876", "gold": "#E3B34E"}
_patch_id = [0]


def _blob(cx, cy, rx, ry, fill, stroke, rng, w=6.5, rot=0):
    return hand_shape(ellipse_pts(cx, cy, rx, ry, rot=rot, n=16), fill, stroke, rng, w, sketch=False)


def _patches(clip_pts, patches, rng):
    _patch_id[0] += 1
    cid = f"patch{_patch_id[0]}"
    sampled = _catmull(_wobble(clip_pts, rng, 1.0), closed=True, per=4)
    inner = "".join(_blob(cx, cy, rx, ry, c, c, rng, 3, rot=r) for cx, cy, rx, ry, c, r in patches)
    return f'<clipPath id="{cid}"><path d="{_path_d(sampled)}"/></clipPath><g clip-path="url(#clip-{cid})">{inner}</g>'.replace(
        f'url(#clip-{cid})', f'url(#{cid})')


def calico_head(rng, face="happy", hat=True):
    """圆润三花猫头:短圆耳、饱满脸颊、橙/棕斑块。"""
    c = CALICO
    s = []
    for cx, rot in [(-46, -16), (46, 16)]:  # 短圆耳
        s.append(_blob(cx, -52, 24, 30, c["base"], c["line"], rng, 6.5, rot=rot))
        s.append(_blob(cx, -50, 12, 17, c["pink"], c["pink"], rng, 3, rot=rot))
    s.append(hand_shape(CAT_PTS, c["base"], c["line"], rng, 7.5, sketch=False))
    s.append(_patches(CAT_PTS, [(-46, -34, 30, 24, c["orange"], -18), (48, -28, 26, 22, c["brown"], 14),
                                (58, 26, 20, 16, c["orange"], 10)], rng))
    s.append(hand_shape(CAT_PTS, "none", c["line"], rng, 7, sketch=False).replace(
        'fill="none"', 'fill="none" fill-opacity="0"'))
    for y, dy in [(-2, -8), (11, 0), (23, 9)]:  # 弯胡须
        s.append(hand_line([(-54, y), (-76, y + dy * 0.5), (-94, y + dy)], c["line"], rng, 4.2))
        s.append(hand_line([(54, y), (76, y + dy * 0.5), (94, y + dy)], c["line"], rng, 4.2))
    s.append(face_svg(face, rng, eye="#5A4632"))
    if hat:
        s.append(accessory_svg("santa", {"accent": [c["red"], c["green"], c["gold"], c["orange"], c["pink"]]}, rng))
    return "".join(s)


def calico_sitting(rng, reach=True):
    """坐姿全身三花猫:梨形身体、尾巴环绕、一只前爪抬起够东西。"""
    c = CALICO
    s = []
    tail = [(-64, 148), (-138, 170), (-182, 132), (-176, 76), (-140, 58)]
    s.append(hand_line(tail, c["orange"], rng, 34))          # 粗尾巴(圆头线)
    s.append(hand_line([(-168, 96), (-176, 76)], c["brown"], rng, 28))  # 尾巴斑
    body = [(-86, 168), (-96, 84), (-72, 6), (-30, -34), (34, -34), (76, 8), (94, 88), (84, 168),
            (40, 186), (-42, 186)]
    s.append(hand_shape(body, c["base"], c["line"], rng, 7.5, sketch=False))
    s.append(_patches(body, [(-62, 60, 42, 52, c["orange"], -12), (66, 96, 38, 48, c["brown"], 10),
                             (30, -16, 30, 22, c["orange"], 8)], rng))
    s.append(hand_shape(body, "none", c["line"], rng, 7, sketch=False).replace(
        'fill="none"', 'fill="none" fill-opacity="0"'))
    s.append(_blob(0, 96, 46, 66, "#FFFFFF", "#F0E2D2", rng, 4))  # 白肚皮
    if reach:  # 抬起的右前爪
        arm = [(44, 62), (86, 6), (122, -52), (146, -44), (112, 18), (74, 76)]
        s.append(hand_shape(arm, c["base"], c["line"], rng, 6.5, sketch=False))
        s.append(_blob(148, -70, 27, 27, c["base"], c["line"], rng, 6.5))
        for dx in (-13, 0, 13):
            s.append(hand_line([(148 + dx, -88), (148 + dx, -76)], c["line"], rng, 3.6))
    s.append(_blob(-46, 176, 34, 20, c["base"], c["line"], rng, 6))   # 脚
    s.append(_blob(48, 176, 34, 20, c["orange"], c["line"], rng, 6))
    s.append(f'<g transform="translate(0 -96)">{calico_head(rng, "happy", hat=True)}</g>')
    scarf = [(-58, -44), (-20, -30), (28, -30), (60, -46), (56, -22), (20, -8), (-26, -8), (-54, -24)]
    s.append(hand_shape(scarf, c["red"], "#A84A44", rng, 5.5, sketch=False))
    s.append(hand_shape([(34, -16), (58, -22), (66, 30), (42, 38)], c["red"], "#A84A44", rng, 5.5, sketch=False))
    return "".join(s)


def xmas_tree(rng, scale=1.0):
    """圆润圣诞树:层层云朵状树冠,不是尖三角。"""
    c = CALICO
    s = [hand_shape([(-26, 330), (26, 330), (20, 262), (-20, 262)], "#9A6A4E", "#8A5A44", rng, 6, sketch=False)]
    layers = [(0, 226, 196, 92, c["green"]), (0, 132, 162, 84, c["green2"]),
              (0, 44, 126, 76, c["green"]), (0, -34, 88, 64, c["green2"])]
    for cx, cy, rx, ry, col in layers:
        bumps = []
        for i in range(9):
            a = math.pi * (i / 8)
            bumps.append((cx + rx * math.cos(a + math.pi), cy + ry * 0.55 * math.sin(a)))
        pts = [(cx - rx, cy - ry * 0.4), (cx - rx * 0.55, cy - ry), (cx, cy - ry * 1.05),
               (cx + rx * 0.55, cy - ry), (cx + rx, cy - ry * 0.4)] + bumps[::-1]
        s.append(hand_shape(pts, col, "#4E7D4A", rng, 6.5, sketch=False))
    s.append(hand_line([(-150, 190), (-60, 232), (50, 226), (148, 182)], c["gold"], rng, 5))
    s.append(hand_line([(-118, 96), (-40, 134), (52, 128), (116, 90)], c["gold"], rng, 5))
    s.append(hand_line([(-84, 12), (-24, 44), (44, 38), (84, 6)], c["gold"], rng, 5))
    for (x, y, col) in [(-108, 196, c["red"]), (30, 214, c["gold"]), (116, 176, "#EFA9C0"),
                        (-66, 104, c["gold"]), (72, 112, c["red"]), (-34, 22, "#EFA9C0"),
                        (48, 30, c["gold"]), (0, -58, c["red"]), (-128, 128, "#FFF3D2"), (132, 118, "#FFF3D2")]:
        s.append(_blob(x, y, 17, 17, col, col, rng, 3))
        s.append(f'<circle cx="{x-5}" cy="{y-6}" r="4.5" fill="#FFFFFF" opacity="0.75"/>')
    s.append(star_path(0, -128, 34, c["gold"], rot=6))
    return f'<g transform="scale({scale})">{"".join(s)}</g>'


def gift_box(rng, w=190, h=150, box="#C45A52", ribbon="#F2D492"):
    def rrect(x1, y1, x2, y2, r=26):
        return [(x1+r, y1), (x2-r, y1), (x2, y1+r), (x2, y2-r), (x2-r, y2), (x1+r, y2), (x1, y2-r), (x1, y1+r)]
    s = [hand_shape(rrect(-w/2, -h/2, w/2, h/2), box, box, rng, 5, sketch=False),
         hand_shape(rrect(-w/2 - 14, -h/2 - 36, w/2 + 14, -h/2 + 10, 20), box, box, rng, 5, sketch=False),
         hand_line([(0, -h/2 - 34), (0, h/2)], ribbon, rng, 20),
         hand_line([(-w/2, 6), (w/2, 6)], ribbon, rng, 14)]
    return "".join(s)


def ornament(rng, r=44, col="#C45A52"):
    return (hand_line([(0, -r - 90), (0, -r - 8)], "#B98A5E", rng, 4)
            + _blob(0, 0, r, r, col, col, rng, 4)
            + hand_line([(-r * 0.7, -r * 0.25), (0, r * 0.12), (r * 0.7, -r * 0.25)], "#FFF3D2", rng, 7)
            + f'<circle cx="{-r*0.36:.0f}" cy="{-r*0.42:.0f}" r="{r*0.16:.0f}" fill="#FFFFFF" opacity="0.8"/>'
            + _blob(0, -r - 6, 13, 11, "#E3B34E", "#C49A3A", rng, 4))


def light_string(rng, x1, y1, x2, y2, sag=150, n=9):
    pts = []
    for i in range(21):
        t = i / 20
        pts.append((x1 + (x2 - x1) * t, y1 + (y2 - y1) * t + sag * 4 * t * (1 - t)))
    s = [hand_line(pts, "#7A8A6E", rng, 4)]
    cols = ["#E8A85C", "#EFA9C0", "#A8C686", "#F2D492", "#E88A7C"]
    for i in range(n):
        t = (i + 0.5) / n
        x = x1 + (x2 - x1) * t; y = y1 + (y2 - y1) * t + sag * 4 * t * (1 - t)
        s.append(hand_line([(x, y), (x, y + 20)], "#7A8A6E", rng, 4))
        s.append(_blob(x, y + 38, 17, 21, cols[i % len(cols)], cols[i % len(cols)], rng, 3))
        s.append(f'<circle cx="{x-5:.0f}" cy="{y+30:.0f}" r="4.5" fill="#FFFFFF" opacity="0.85"/>')
    return "".join(s)


def snowflake(rng, r=30):
    s = []
    for ang in (0, 60, 120):
        a = math.radians(ang)
        s.append(hand_line([(-r * math.cos(a), -r * math.sin(a)), (r * math.cos(a), r * math.sin(a))],
                           "#B9CFDE", rng, 6))
    for ang in (0, 60, 120, 180, 240, 300):
        a = math.radians(ang)
        s.append(_blob(r * math.cos(a), r * math.sin(a), 6, 6, "#DCEAF2", "#DCEAF2", rng, 2))
    s.append(_blob(0, 0, 7, 7, "#DCEAF2", "#B9CFDE", rng, 3))
    return "".join(s)


def paw_print(rng, col="#E3B7A0"):
    s = [_blob(0, 12, 19, 15, col, col, rng, 3)]
    for dx, dy in [(-24, -6), (-9, -16), (9, -16), (24, -6)]:
        s.append(_blob(dx, dy, 8.5, 10.5, col, col, rng, 3))
    return "".join(s)


def scene_foreground(brief, pal, seed):
    """圣诞的小花猫:故事画面构图。返回 (svg, mains_for_qc, fillers_for_qc)。"""
    rng = random.Random(seed)
    c = CALICO
    parts, mains, fillers = [], [], []
    # 串灯(顶部两道弧)
    parts.append(light_string(rng, -30, 130, 720, 70, sag=175, n=8))
    parts.append(light_string(rng, 720, 70, 1470, 160, sag=185, n=8))
    # 雪花与星星散布
    for i in range(42):
        x, y = rng.uniform(50, W - 50), rng.uniform(60, H - 420)
        kind = rng.random()
        if kind < 0.45:
            parts.append(f'<g transform="translate({x:.0f} {y:.0f}) rotate({rng.uniform(0,60):.0f})">'
                         f'{snowflake(rng, rng.uniform(20, 36))}</g>')
        elif kind < 0.75:
            parts.append(star_path(x, y, rng.uniform(13, 22), "#E3B34E", rot=rng.uniform(-16, 16)))
        else:
            parts.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{rng.uniform(4,8):.0f}" fill="#E8DCC8"/>')
        fillers.append({"x": x, "y": y})
    moon_pts = [(285 + 68 * math.cos(math.radians(a)), 430 + 68 * math.sin(math.radians(a)))
                for a in range(-58, -303, -18)]
    parts.append(hand_line(moon_pts, "#F2D492", rng, 40))
    for (x, y, r) in [(520, 470, 26), (980, 420, 22), (1240, 640, 26), (180, 860, 20)]:
        parts.append(hand_line([(x, y - 130), (x, y - r)], "#C9A86A", rng, 3.5))
        parts.append(star_path(x, y, r, "#E3B34E", rot=8))
        fillers.append({"x": x, "y": y})
    # 圣诞树(右)
    parts.append(f'<g transform="translate(1046 1060)">{xmas_tree(rng, 1.55)}</g>')
    mains.append({"x": 1046, "y": 1060, "radius": 330, "spec": brief["main_motifs"][0], "scale": 1.4})
    # 树下礼物
    parts.append(f'<g transform="translate(880 1650) rotate(-4)">{gift_box(rng, 210, 160, c["green"], "#F2D492")}</g>')
    parts.append(f'<g transform="translate(1180 1700) rotate(5)">{gift_box(rng, 170, 135, "#EFA9C0", "#FFF3D2")}</g>')
    # 主角:坐姿三花猫伸爪够挂饰(左中)
    parts.append(f'<g transform="translate(470 1300) scale(1.9)">{calico_sitting(rng, reach=True)}</g>')
    mains.append({"x": 470, "y": 1300, "radius": 300, "spec": brief["main_motifs"][0], "scale": 1.9})
    # 爪子够的挂饰球(悬在爪边)
    parts.append(f'<g transform="translate(820 960)">{ornament(rng, 52, c["red"])}</g>')
    parts.append(f'<g transform="translate(700 740)">{ornament(rng, 38, "#7FA876")}</g>')
    # 小猫钻礼物盒(左下)
    parts.append(f'<g transform="translate(320 2240)">'
                 f'<g transform="translate(0 -205) scale(1.05)">{calico_head(rng, "o", hat=False)}</g>'
                 f'{gift_box(rng, 300, 210, c["red"], "#F2D492")}'
                 f'{_blob(-96, -128, 34, 24, c["base"], c["line"], rng, 6)}'
                 f'{_blob(96, -128, 34, 24, c["orange"], c["line"], rng, 6)}</g>')
    mains.append({"x": 320, "y": 2180, "radius": 190, "spec": brief["main_motifs"][0], "scale": 1.05})
    # 小猫玩彩球(右下,侧身趴)
    parts.append(f'<g transform="translate(1030 2260) scale(1.15)">'
                 f'{_blob(30, 66, 118, 62, c["base"], c["line"], rng, 7)}'
                 f'{_patches(ellipse_pts(30, 66, 118, 62), [(-30, 30, 44, 34, c["orange"], -10), (84, 78, 38, 30, c["brown"], 8)], rng)}'
                 f'<g transform="translate(-104 -6) scale(0.92)">{calico_head(rng, "happy", hat=True)}</g>'
                 f'{hand_line([(140, 40), (196, -6), (206, -58)], c["orange"], rng, 30)}'
                 f'{_blob(-58, 116, 40, 20, c["base"], c["line"], rng, 6)}'
                 f'{_blob(96, 116, 40, 20, c["orange"], c["line"], rng, 6)}</g>')
    parts.append(f'<g transform="translate(760 2330)">{ornament(rng, 56, "#E3B34E")}</g>')
    mains.append({"x": 1030, "y": 2260, "radius": 200, "spec": brief["main_motifs"][0], "scale": 1.15})
    # 爪印小路
    for i, (x, y, r) in enumerate([(560, 1960, -18), (660, 2050, 12), (580, 2150, -14), (690, 2240, 10)]):
        parts.append(f'<g transform="translate({x} {y}) rotate({r})">{paw_print(rng)}</g>')
        fillers.append({"x": x, "y": y})
    # 冬青与糖果点缀
    for (x, y) in [(180, 620), (1260, 560), (240, 1080)]:
        parts.append(f'<g transform="translate({x} {y})">'
                     + _blob(-26, 0, 34, 18, c["green"], "#4E7D4A", rng, 5, rot=-28)
                     + _blob(26, 0, 34, 18, c["green2"], "#4E7D4A", rng, 5, rot=28)
                     + _blob(0, 16, 13, 13, c["red"], c["red"], rng, 3)
                     + _blob(-18, 26, 11, 11, c["red"], c["red"], rng, 3)
                     + _blob(18, 26, 11, 11, c["red"], c["red"], rng, 3) + "</g>")
        fillers.append({"x": x, "y": y})
    snow_ground = [(-60, 2560), (-60, 2440), (300, 2388), (700, 2436), (1080, 2396), (1500, 2452), (1500, 2560)]
    parts.insert(0, hand_shape(snow_ground, "#FFFFFF", "#E8E2D4", rng, 5, sketch=False))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
           f'<defs>{filler_defs(pal)}</defs>'
           f'<g id="layer-top-foreground-transparent">{"".join(parts)}</g></svg>')
    return svg, mains, fillers


# ---------------- 3 张底部背景 ----------------
def _blobs(base, colors, gid, strength=0.85, seed=7):
    rng = random.Random(seed)
    grads, circles = "", ""
    for i in range(7):
        c = colors[i % len(colors)]
        cx, cy = rng.uniform(0, W), rng.uniform(0, H)
        r = rng.uniform(430, 720)
        grads += (f'<radialGradient id="{gid}{i}"><stop offset="0%" stop-color="{c}" stop-opacity="{strength}"/>'
                  f'<stop offset="70%" stop-color="{c}" stop-opacity="{strength*0.5:.2f}"/>'
                  f'<stop offset="100%" stop-color="{c}" stop-opacity="0"/></radialGradient>')
        circles += f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="{r:.0f}" fill="url(#{gid}{i})"/>'
    return f'<rect width="{W}" height="{H}" fill="{base}"/><defs>{grads}</defs>{circles}'


def background_svg(name, pal, mains, seed):
    rng = random.Random(seed + 99)
    if name == "white":
        body = f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>'
    elif name == "blobs":
        body = _blobs(pal["bg_base"], pal["blobs"], "gb", seed=seed)
    elif name == "warm":
        body = _blobs(pal["bg_base"], pal["warm_blobs"], "gw", strength=0.95, seed=seed + 3)
    elif name == "ghost":
        ghosts = ""
        for m in mains[::5][:4]:
            ghosts += (f'<g opacity="0.15" filter="url(#soft)" transform="translate({m["x"]:.0f} {m["y"]:.0f}) '
                       f'scale({m["scale"]*2.2:.2f})">{cat_head_v3(m["spec"], pal, rng)}</g>')
        body = (f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>'
                f'<defs><filter id="soft" x="-60%" y="-60%" width="220%" height="220%">'
                f'<feGaussianBlur stdDeviation="20"/></filter></defs>{ghosts}')
    elif name == "dark":
        stars = "".join(f'<circle cx="{rng.uniform(0,W):.0f}" cy="{rng.uniform(0,H):.0f}" '
                        f'r="{rng.uniform(2,5):.1f}" fill="#FFFFFF" opacity="0.5"/>' for _ in range(90))
        body = f'<rect width="{W}" height="{H}" fill="{pal["dark"]}"/><defs>{filler_defs(pal)}</defs>{stars}'
    else:
        raise ValueError(f"未知背景: {name}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
            f'<g id="layer-bottom-background-{name}">{body}</g></svg>')



# ---------------- v3:满屏猫头(按参考图重新学习) ----------------
# 参考图要点:头宽扁椭圆(宽:高≈1.35:1)、耳朵小而圆尖、轮廓光滑粗细基本一致、
# 描边色=填充的深色版、胡须粗短同描边色、五官极简、腮红圆点;
# 排版为错行网格、大小基本一致、边缘有半个头、填空元素散在间隙、留白充足。
def smooth_shape(pts, fill, stroke, w=7.5):
    sampled = _catmull(pts, closed=True, per=6)
    return (f'<path d="{_path_d(sampled)}" fill="{fill}" stroke="{stroke}" stroke-width="{w}" '
            f'stroke-linejoin="round" stroke-linecap="round"/>')


def smooth_line(pts, color, w=6):
    sampled = _catmull(pts, closed=False, per=6)
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in sampled)
    return (f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


# 宽扁猫头轮廓(半宽75,半高56)
HEAD_PTS = [(-52, -52), (-60, -30), (-74, -6), (-72, 24), (-50, 46), (-16, 56),
            (22, 55), (54, 44), (72, 20), (74, -10), (62, -32), (50, -52),
            (34, -40), (8, -36), (-22, -36), (-40, -42)]


def cat_head_v3(spec, pal, rng):
    fill, line = spec["fill"], spec["stroke"]
    s = []
    # 耳朵内侧
    s.append(smooth_shape(ellipse_pts(-47, -40, 10, 13, rot=-14), "#F2C4CE", "#F2C4CE", 3))
    s.append(smooth_shape(ellipse_pts(47, -40, 10, 13, rot=14), "#F2C4CE", "#F2C4CE", 3))
    s.append(smooth_shape(HEAD_PTS, fill, line, 6.4))
    if spec.get("calico") and fill in ("#FFF6E8", "#FFFFFF", "#F7E3C3", "#F6D8C8", "#FFF8EE"):
        patch_sets = [
            [(-44, -26, 30, 22, "#E8A85C", -16), (46, -22, 26, 20, "#9A6A4E", 12), (56, 24, 18, 14, "#E8A85C", 8)],
            [(44, -28, 28, 21, "#E8A85C", 14), (-48, -20, 24, 19, "#9A6A4E", -10), (-56, 26, 17, 13, "#9A6A4E", -6)],
            [(-20, -34, 26, 18, "#9A6A4E", -6), (52, 18, 20, 16, "#E8A85C", 10), (-58, 22, 16, 13, "#E8A85C", -8)],
            [(18, -36, 24, 17, "#E8A85C", 8), (-52, 14, 19, 15, "#9A6A4E", -12), (58, -18, 18, 14, "#9A6A4E", 10)],
        ]
        s.append(_patches(HEAD_PTS, rng.choice(patch_sets), rng))
        s.append(smooth_shape(HEAD_PTS, "none", line, 6.4).replace(
            'fill="none"', 'fill="none" fill-opacity="0"'))
    # 粗短胡须(同描边色)
    for (y1, y2) in [(-6, -14), (6, 4), (18, 22)]:
        s.append(smooth_line([(-62, y1), (-92, y2)], line, 6))
        s.append(smooth_line([(62, y1), (92, y2)], line, 6))
    face = spec.get("face", "happy")
    if face == "sleepy":
        s.append(smooth_line([(-36, 2), (-26, 9), (-16, 2)], line, 5.5))
        s.append(smooth_line([(16, 2), (26, 9), (36, 2)], line, 5.5))
    elif face == "glasses":
        for cx in (-26, 26):
            s.append(smooth_shape(ellipse_pts(cx, 4, 17, 17), "none", "#EFA9C0", 5.5).replace(
                'fill="none"', 'fill="none" fill-opacity="0"'))
            s.append(f'<circle cx="{cx}" cy="4" r="4.6" fill="{line}"/>')
        s.append(smooth_line([(-9, 2), (0, -2), (9, 2)], "#EFA9C0", 5))
    else:
        s.append(f'<circle cx="-25" cy="4" r="5" fill="{line}"/><circle cx="25" cy="4" r="5" fill="{line}"/>')
    if face == "o":
        s.append(smooth_shape(ellipse_pts(0, 22, 6, 7), "none", line, 4.5).replace(
            'fill="none"', 'fill="none" fill-opacity="0"'))
    elif face == "tongue":
        s.append(smooth_shape([(-8, 16), (0, 21), (8, 16), (6, 30), (0, 33), (-6, 30)],
                              "#F6B8C4", "#D98CA6", 4))
    else:
        s.append(smooth_line([(-9, 17), (-4.5, 23), (0, 18), (4.5, 23), (9, 17)], line, 4.5))
    s.append(f'<circle cx="-44" cy="22" r="9" fill="#F2A9B8" opacity="0.55"/>'
             f'<circle cx="44" cy="22" r="9" fill="#F2A9B8" opacity="0.55"/>')
    acc = spec.get("accessory", "none")
    if acc == "santa":
        s.append(f'<g transform="translate(8 -26) scale(0.8)">{accessory_svg("santa", pal, rng)}</g>')
    elif acc == "bow":
        s.append(accessory_svg("bow", pal, rng))
    elif acc == "star":
        s.append(star_path(38, -44, 17, "#E3B34E", rot=10))
    elif acc == "holly":
        s.append(smooth_shape(ellipse_pts(-52, -44, 20, 11, rot=-30), "#5E8A5A", "#4E7D4A", 4))
        s.append(smooth_shape(ellipse_pts(-24, -50, 20, 11, rot=24), "#7FA876", "#4E7D4A", 4))
        s.append(f'<circle cx="-38" cy="-34" r="8" fill="#C45A52"/><circle cx="-26" cy="-28" r="7" fill="#C45A52"/>')
    elif acc in ("birthday", "party"):
        s.append(f'<g transform="translate(0 -14)">{accessory_svg(acc, pal, rng)}</g>')
    elif acc == "flower":
        s.append(accessory_svg("flower", pal, rng))
    return "".join(s)


def filler_v3(name, pal, rng):
    a = pal["accent"]
    if name == "pinkheart":
        return smooth_shape(heart_pts(0,2,30),"#F6B8C8","#E08AA0",4.5)+smooth_shape(heart_pts(-13,-8,13),"#FBD3DE","#E08AA0",3.5)
    if name == "greenheart":
        return smooth_shape(heart_pts(0,2,30),"#B8D8B0","#7FA876",4.5)+star_path(-8,-8,9,"#FFFFFF")
    if name == "bowheart":
        return smooth_shape(heart_pts(0,4,30),"#F9CBD6","#E08AA0",4.5)+smooth_shape([(-4,-24),(-26,-36),(-28,-16),(-6,-14)],"#C45A52","#A84A44",4)+smooth_shape([(4,-24),(26,-36),(28,-16),(6,-14)],"#C45A52","#A84A44",4)
    if name == "meteor":
        return star_path(-18,-14,20,"#F2C879")+smooth_line([(-4,-4),(34,22)],"#F6B8C8",7)+smooth_line([(-10,4),(24,28)],"#B8D8B0",6)+smooth_line([(0,-12),(38,6)],"#A8C8E0",6)
    if name == "newtree":
        t=""
        for i,(w,y) in enumerate([(46,26),(38,2),(28,-20)]):
            t+=smooth_shape([(-w,y),(0,y-34),(w,y)],["#8AB884","#7FA876","#6E9A68"][i],"#5E8A5A",4.5)
        return t+star_path(0,-58,13,"#F2C879")+smooth_shape([(-8,28),(8,28),(8,42),(-8,42)],"#A67C52","#8A6242",4)
    if name == "cane":
        return smooth_line([(8,34),(8,-18),(0,-32),(-14,-30),(-18,-16)],"#E88A9A",17)+smooth_line([(-1,22),(17,14)],"#FFFFFF",7)+smooth_line([(-1,4),(17,-4)],"#FFFFFF",7)
    if name == "ginger":
        return smooth_shape(ellipse_pts(0,-24,19,19),"#D9A679","#B07A4A",4.5)+smooth_shape([(-14,-8),(14,-8),(20,26),(6,30),(0,14),(-6,30),(-20,26)],"#D9A679","#B07A4A",4.5)+'<circle cx="0" cy="2" r="4.5" fill="#C45A52"/>'
    if name == "snowman2":
        return smooth_shape(ellipse_pts(0,20,27,24),"#FFFFFF","#B8CCD8",4.5)+smooth_shape(ellipse_pts(0,-18,20,19),"#FFFFFF","#B8CCD8",4.5)+smooth_line([(-18,-2),(18,-2)],"#C45A52",9)
    if name == "straw_s":
        return smooth_shape([(-24,-14),(24,-14),(14,20),(0,34),(-14,20)],"#F68AA8","#E06A8A",4)+smooth_shape([(-16,-16),(-4,-28),(2,-16),(12,-28),(18,-14),(0,-8)],"#7AAA6A","#5E8A4E",3.5)
    if name == "candy_s":
        return smooth_shape([(-36,-14),(-16,0),(-36,14)],"#F6C8D8","#E08AA0",4)+smooth_shape([(36,-14),(16,0),(36,14)],"#F6C8D8","#E08AA0",4)+'<circle cx="0" cy="0" r="20" fill="#F68AA8" stroke="#E06A8A" stroke-width="4"/>'
    if name == "clip_s":
        return smooth_shape([(-30,-8),(30,-8),(30,10),(-30,10)],"#F8D84E","#E0B84E",4)+smooth_shape(heart_pts(0,-16,13),"#F68AA8","#E06A8A",3.5)
    if name == "greyheart_s":
        return '<circle cx="-14" cy="-10" r="16" fill="#5A5E66"/><circle cx="14" cy="-10" r="16" fill="#5A5E66"/>'+smooth_shape([(-28,-4),(28,-4),(0,36)],"#5A5E66","#5A5E66",3)
    if name == "yellowstar_s":
        return star_path(0,0,26,"#F8D84E")
    if name == "brush_s":
        return smooth_line([(-22,38),(16,-14)],"#C9A87A",9)+smooth_shape([(10,-20),(30,-42),(42,-30),(24,-8)],"#8AB8D8","#6A94B8",4)
    if name == "paint_s":
        return '<circle cx="-16" cy="-8" r="13" fill="#F6A8BC"/><circle cx="16" cy="-14" r="11" fill="#A8D8C8"/><circle cx="2" cy="16" r="12" fill="#F2C879"/>'
    if name == "star_s":
        return star_path(0,0,24,"#F2C879")
    if name == "earphone":
        return '<circle cx="-20" cy="-26" r="14" fill="#FFFFFF" stroke="#C9B8A8" stroke-width="4.5"/><circle cx="24" cy="-34" r="14" fill="#FFFFFF" stroke="#C9B8A8" stroke-width="4.5"/>'+smooth_line([(-20,-12),(-28,20),(0,44),(30,20),(24,-20)],"#C9B8A8",5)
    if name == "coffeecup":
        return smooth_shape([(-32,-22),(32,-22),(26,34),(0,42),(-26,34)],"#FFF6EA","#A67C52",4.5)+smooth_shape(ellipse_pts(0,-22,32,9),"#A67C52","#8A6242",3.5)+smooth_line([(32,-8),(48,2),(32,20)],"#A67C52",7)+smooth_line([(-12,-40),(-18,-54)],"#D8C8B8",5)+smooth_line([(10,-40),(4,-54)],"#D8C8B8",5)
    if name == "pinkheart_s":
        return smooth_shape(heart_pts(0,2,28),"#F6A8BC","#E08AA0",4.5)
    if name == "brownheart_s":
        return smooth_shape(heart_pts(0,2,28),"#C9A87A","#A87A52",4.5)
    if name == "spoon":
        return smooth_shape(ellipse_pts(0,-26,17,24),"#F6D8A8","#D8A868",4.5)+smooth_line([(0,-4),(0,42)],"#D8A868",9)
    if name == "fork":
        return smooth_line([(-14,-42),(-14,-12)],"#B8C8D8",7)+smooth_line([(0,-42),(0,-12)],"#B8C8D8",7)+smooth_line([(14,-42),(14,-12)],"#B8C8D8",7)+smooth_line([(-14,-12),(14,-12)],"#B8C8D8",7)+smooth_line([(0,-12),(0,42)],"#8AA8C0",9)
    if name == "tree_s":
        return smooth_shape([(-36,30),(0,-52),(36,30)],"#7A9A6A","#5E7A4E",4.5)+star_path(0,-58,13,"#F2C879")+'<circle cx="-12" cy="2" r="6" fill="#E88A8A"/><circle cx="14" cy="16" r="6" fill="#F6B8C8"/><circle cx="2" cy="-24" r="6" fill="#F2C879"/>'
    if name == "stocking_s":
        return smooth_shape([(-18,-42),(18,-42),(18,-8),(38,8),(32,26),(0,20),(-18,2)],"#C45A52","#A84A44",4.5)+smooth_shape([(-20,-46),(20,-46),(20,-32),(-20,-32)],"#FFF6EA","#D8C8B8",4)+star_path(2,-2,10,"#F2C879")
    if name == "vinyl_s":
        return '<circle cx="0" cy="0" r="34" fill="#3A3A3A" stroke="#222222" stroke-width="4.5"/><circle cx="0" cy="0" r="13" fill="#8AB8D8"/><circle cx="0" cy="0" r="3.5" fill="#FFF6EA"/>'
    if name == "pawprint":
        return smooth_shape(ellipse_pts(0,12,20,16),"#F6B8C8","#E08AA0",4)+''.join(f'<ellipse cx="{x}" cy="{y}" rx="8" ry="10" fill="#F6B8C8" stroke="#E08AA0" stroke-width="3.5"/>' for x,y in [(-24,-8),(-8,-16),(8,-16),(24,-8)])
    if name == "musicnote":
        staff=''.join(smooth_line([(-52,y-26),(52,y-34)],"#C9B8A8",4) for y in (0,13,26,39,52))
        notes=smooth_shape(ellipse_pts(-26,16,13,9,rot=-18),"#7AB0D8","#4A7AA8",4)+smooth_line([(-14,12),(-14,-26)],"#7AB0D8",6)+smooth_shape(ellipse_pts(18,2,13,9,rot=-18),"#E88AA0","#C46A82",4)+smooth_line([(30,-2),(30,-40)],"#E88AA0",6)+smooth_shape([(30,-40),(48,-32),(48,-16),(30,-24)],"#F6C8D8","#C46A82",4)
        return staff+notes
    if name == "peachheart":
        return smooth_shape(heart_pts(0,2,30),"#FBD0DC","#E88AA0",4.5)+smooth_shape(heart_pts(0,4,17),"#F6A8BC","#E88AA0",3.5)
    if name == "pudding_s":
        return smooth_shape([(-30,26),(-24,-16),(0,-24),(24,-16),(30,26)],"#F8D8A8","#D8A868",4.5)+'<circle cx="0" cy="-28" r="8" fill="#E88A8A"/>'
    if name == "lolli_s":
        return '<circle cx="0" cy="-14" r="30" fill="#D8EAD0" stroke="#8AB884" stroke-width="4.5"/>'+smooth_line([(-20,-28),(20,0)],"#FFFFFF",10)+smooth_line([(0,16),(0,44)],"#E8D8C8",7)
    if name == "apple_s":
        return smooth_shape([(-24,-12),(-10,-24),(0,-17),(10,-24),(24,-12),(28,10),(14,32),(0,36),(-14,32),(-28,10)],"#E88A8A","#C45A5A",4.5)+smooth_line([(0,-18),(3,-32)],"#8A6242",6)+smooth_shape(ellipse_pts(15,-30,13,7,rot=-24),"#8AB884","#5E8A5A",3.5)
    if name == "coffee_s":
        return smooth_shape([(-28,-10),(28,-10),(24,28),(0,34),(-24,28)],"#FFF6EA","#C9A87A",4.5)+smooth_line([(-12,-24),(-18,-38),(-12,-50)],"#D8C8B8",5)+smooth_line([(10,-24),(4,-38),(10,-50)],"#D8C8B8",5)
    if name == "spark4":
        return smooth_shape([(0,-34),(8,-8),(34,0),(8,8),(0,34),(-8,8),(-34,0),(-8,-8)],"#F2C879","#E0A94E",3.5)
    if name == "bib":
        return smooth_shape([(-40,-30),(40,-30),(30,28),(0,44),(-30,28)],"#F6B8C8","#E08AA0",4.5)+smooth_shape(heart_pts(0,8,16),"#FFFFFF","#E08AA0",3.5)
    if name == "goldbell":
        return smooth_line([(-36,-24),(0,-6),(36,-24)],"#C45A52",9)+'<circle cx="0" cy="16" r="20" fill="#F2C879" stroke="#C98F3A" stroke-width="4.5"/><circle cx="0" cy="23" r="4" fill="#8A6A3A"/>'
    if name == "ornament":
        return smooth_shape(ellipse_pts(0,8,27,27),"#F6B8C8","#E08AA0",4.5)+star_path(0,8,11,"#FFFFFF")
    if name == "star":
        return star_path(0, 0, rng.uniform(20, 27), rng.choice(["#E8A85C", "#C98A4B", "#E3B34E"]), rot=rng.uniform(-16, 16))
    if name == "bow":
        col = rng.choice(["#C98A4B", "#5E8A5A", "#EFA9C0"])
        left = [(0, 0), (-26, -16), (-34, 0), (-26, 16)]
        right = [(0, 0), (26, -16), (34, 0), (26, 16)]
        return (smooth_shape(left, "none", col, 5.5).replace('fill="none"', 'fill="none" fill-opacity="0"')
                + smooth_shape(right, "none", col, 5.5).replace('fill="none"', 'fill="none" fill-opacity="0"')
                + smooth_line([(-4, 8), (-12, 30)], col, 5) + smooth_line([(4, 8), (12, 30)], col, 5))
    if name == "fish":
        body = [(-36, 0), (-14, -15), (16, -13), (30, 0), (16, 13), (-14, 15)]
        tail = [(28, 0), (48, -16), (48, 16)]
        return (smooth_shape(body, "#C9C6F2", "#B3AFEA", 4.5) + smooth_shape(tail, "#C9C6F2", "#B3AFEA", 4.5)
                + '<circle cx="-18" cy="-3" r="3.4" fill="#8E8AD8"/>')
    if name == "tree":  # 圣诞树:圆润三层松塔+星星+小球
        return (smooth_line([(0, 40), (0, 26)], "#8A5A44", 8)
                + smooth_shape([(-30, 28), (-18, 2), (18, 2), (30, 28)], "#7FA876", "#5E8A5A", 4.5)
                + smooth_shape([(-24, 6), (-13, -18), (13, -18), (24, 6)], "#8AB884", "#5E8A5A", 4.5)
                + smooth_shape([(-17, -14), (0, -38), (17, -14)], "#A8C49A", "#5E8A5A", 4.5)
                + star_path(0, -44, 11, "#E3B34E")
                + '<circle cx="-13" cy="16" r="5" fill="#E8A9B8"/><circle cx="12" cy="20" r="5" fill="#F2D492"/>'
                + '<circle cx="0" cy="-4" r="5" fill="#D98A7C"/><circle cx="-8" cy="-24" r="4.5" fill="#F2D492"/>')
    if name == "roundtree":
        col = rng.choice(["#5E8A5A", "#C98A4B", "#7FA876"])
        return (smooth_line([(0, 34), (0, 12)], "#8A5A44", 7)
                + smooth_shape(ellipse_pts(-16, -2, 19, 19), col, col, 4)
                + smooth_shape(ellipse_pts(16, -6, 20, 20), col, col, 4)
                + smooth_shape(ellipse_pts(0, -24, 21, 21), col, col, 4))
    if name == "leaf":
        col = rng.choice(["#C98A4B", "#5E8A5A", "#B98A5E"])
        pts = [(0, -34), (22, -12), (18, 18), (0, 34), (-18, 18), (-22, -12)]
        return (smooth_shape(pts, "none", col, 4.5).replace('fill="none"', 'fill="none" fill-opacity="0"')
                + smooth_line([(0, -30), (0, 30)], col, 4)
                + smooth_line([(0, -8), (12, -16)], col, 3.5) + smooth_line([(0, 10), (-12, 2)], col, 3.5))
    if name == "sprig":
        col = "#B98A5E"
        s = [smooth_line([(0, 40), (2, -34)], col, 4.5)]
        for (x, y) in [(-16, -22), (16, -30), (-20, 2), (18, -6), (0, -40)]:
            s.append(smooth_shape(ellipse_pts(x, y, 12, 12), "#D9B89A", "#D9B89A", 3))
        return "".join(s)
    if name == "flower":
        s = []
        for (x, y) in [(-20, 8), (0, -12), (20, 6), (-8, 24), (14, 26)]:
            for i in range(5):
                ang = math.radians(i * 72)
                s.append(f'<circle cx="{x + 8*math.cos(ang):.0f}" cy="{y + 8*math.sin(ang):.0f}" r="7" fill="#F6C3A8"/>')
            s.append(f'<circle cx="{x}" cy="{y}" r="4" fill="#E8A85C"/>')
        return "".join(s)
    if name == "snowflake":
        return snowflake(rng, rng.uniform(24, 32))
    if name == "gift":
        col = rng.choice(["#C45A52", "#5E8A5A", "#EFA9C0"])
        return (smooth_shape([(-30, -14), (30, -14), (30, 30), (-30, 30)], col, col, 4)
                + smooth_shape([(-36, -30), (36, -30), (36, -12), (-36, -12)], col, col, 4)
                + smooth_line([(0, -30), (0, 30)], "#F2D492", 9))
    if name == "holly":
        return (smooth_shape(ellipse_pts(-22, 0, 26, 14, rot=-28), "#5E8A5A", "#4E7D4A", 4.5)
                + smooth_shape(ellipse_pts(22, 0, 26, 14, rot=28), "#7FA876", "#4E7D4A", 4.5)
                + '<circle cx="0" cy="14" r="10" fill="#C45A52"/><circle cx="-14" cy="22" r="8" fill="#C45A52"/>'
                '<circle cx="14" cy="22" r="8" fill="#C45A52"/>')
    if name == "candy":
        return (smooth_line([(0, 36), (0, -16), (8, -30), (24, -30), (27, -16)], "#FFFFFF", 16)
                + smooth_line([(-7, 24), (7, 14)], "#C45A52", 9)
                + smooth_line([(-7, 2), (7, -8)], "#C45A52", 9))
    if name == "ornament":
        col = rng.choice(["#C45A52", "#E3B34E", "#7FA876", "#EFA9C0"])
        return (smooth_line([(0, -44), (0, -28)], "#B98A5E", 4.5)
                + smooth_shape(ellipse_pts(0, 2, 27, 27), col, col, 4)
                + smooth_line([(-18, -6), (0, 6), (18, -6)], "#FFF3D2", 6)
                + '<circle cx="-10" cy="-12" r="5" fill="#FFFFFF" opacity="0.85"/>'
                + smooth_shape(ellipse_pts(0, -28, 9, 8), "#E3B34E", "#C49A3A", 3.5))
    if name == "bell":
        return (smooth_shape([(-24, 22), (-20, -8), (-8, -26), (8, -26), (20, -8), (24, 22), (12, 30), (-12, 30)],
                             "#F2D492", "#D9A441", 5)
                + smooth_line([(-24, 16), (24, 16)], "#D9A441", 5)
                + '<circle cx="0" cy="36" r="8" fill="#C45A52"/>'
                + smooth_shape(ellipse_pts(0, -32, 9, 9), "#C45A52", "#C45A52", 3))
    if name == "heart":
        pts = [(0, 26), (-26, 2), (-28, -14), (-14, -26), (0, -14), (14, -26), (28, -14), (26, 2)]
        return smooth_shape(pts, rng.choice(["#EFA9C0", "#E88A7C", "#F2C4CE"]), "#D98CA6", 5)
    if name == "paw":
        col = rng.choice(["#E3B7A0", "#EFA9C0", "#D9B89A"])
        s2 = [smooth_shape(ellipse_pts(0, 14, 20, 16), col, col, 3)]
        for dx, dy in [(-25, -4), (-9, -15), (9, -15), (25, -4)]:
            s2.append(smooth_shape(ellipse_pts(dx, dy, 9, 11), col, col, 3))
        return "".join(s2)
    if name == "lantern":
        return (smooth_line([(0, -42), (0, -30)], "#C49A72", 4)
                + smooth_shape(ellipse_pts(0, 0, 30, 26), "#E88A7C", "#D9766A", 4.5)
                + smooth_line([(-16, -22), (-18, 22)], "#F2C49B", 4)
                + smooth_line([(16, -22), (18, 22)], "#F2C49B", 4)
                + smooth_line([(0, -26), (0, 26)], "#F2C49B", 4)
                + smooth_line([(0, 28), (0, 44)], "#E3B34E", 5))
    if name == "plum":
        s2 = [smooth_line([(-6, 36), (0, 6), (10, -20)], "#8A6A52", 5)]
        for (x, y) in [(-18, -8), (14, -26), (-2, -34), (20, 2), (-24, 14)]:
            for i in range(5):
                ang = math.radians(i * 72)
                s2.append(f'<circle cx="{x + 8*math.cos(ang):.0f}" cy="{y + 8*math.sin(ang):.0f}" r="7.5" fill="#F2B8C6"/>')
            s2.append(f'<circle cx="{x}" cy="{y}" r="3.6" fill="#E3B34E"/>')
        return "".join(s2)
    if name == "tangerine":
        return (smooth_shape(ellipse_pts(0, 6, 27, 24), "#F2B879", "#E8A85C", 4.5)
                + smooth_shape(ellipse_pts(8, -22, 16, 8, rot=-24), "#A8BC96", "#8AA87C", 4)
                + smooth_line([(0, -16), (0, -24)], "#8A6A52", 4.5))
    if name == "coin":
        return (smooth_shape(ellipse_pts(0, 0, 24, 24), "#F2D492", "#D9A441", 4.5)
                + smooth_shape([(-8, -8), (8, -8), (8, 8), (-8, 8)], "#FFF3D2", "#D9A441", 4))
    if name == "firework":
        s2 = []
        for ang in range(0, 360, 45):
            a = math.radians(ang)
            s2.append(smooth_line([(10 * math.cos(a), 10 * math.sin(a)),
                                   (30 * math.cos(a), 30 * math.sin(a))],
                                  rng.choice(["#E8A9B8", "#E3B34E", "#D98A7C"]), 5))
            s2.append(f'<circle cx="{38*math.cos(a):.0f}" cy="{38*math.sin(a):.0f}" r="4" fill="#E3B34E"/>')
        return "".join(s2)
    if name == "glint":  # 刺啦刺啦四角闪光
        c = rng.choice(["#E8B34E", "#E8A9B8", "#F2C49B"])
        return smooth_shape([(0, -30), (9, -9), (30, 0), (9, 9), (0, 30), (-9, 9), (-30, 0), (-9, -9)], c, c, 9)
    if name == "ribbon":
        return (smooth_shape(ellipse_pts(-20, 0, 20, 13, rot=-28), "#F2B8C6", "#E89AB0", 4)
                + smooth_shape(ellipse_pts(20, 0, 20, 13, rot=28), "#F2B8C6", "#E89AB0", 4)
                + smooth_shape(ellipse_pts(0, 0, 9, 9), "#E89AB0", "#E89AB0", 3)
                + smooth_line([(-6, 8), (-14, 30)], "#F2B8C6", 7)
                + smooth_line([(6, 8), (14, 30)], "#F2B8C6", 7))
    if name == "cherry":
        return (smooth_line([(0, -30), (-14, 8)], "#8AA87C", 4.5)
                + smooth_line([(0, -30), (16, 2)], "#8AA87C", 4.5)
                + smooth_shape(ellipse_pts(10, -32, 16, 8, rot=-20), "#A8BC96", "#8AA87C", 4)
                + smooth_shape(ellipse_pts(-16, 18, 17, 17), "#E88A9A", "#D9768A", 4.5)
                + smooth_shape(ellipse_pts(18, 12, 15, 15), "#F2A9B8", "#E88A9A", 4.5))
    if name == "strawberry":
        return (smooth_shape([(0, 34), (-24, 2), (-18, -20), (18, -20), (24, 2)], "#F2A9B8", "#E88A9A", 4.5)
                + smooth_shape(ellipse_pts(0, -24, 18, 8), "#A8BC96", "#8AA87C", 4)
                + "".join(f'<circle cx="{x}" cy="{y}" r="2.6" fill="#FFF3E2"/>' for x, y in [(-10, -4), (8, -8), (0, 10), (-6, 20), (12, 6)]))
    if name == "cloud":
        return smooth_shape([(-30, 14), (-34, -2), (-18, -14), (-6, -26), (10, -24), (22, -12), (34, -2), (30, 14)],
                            "#FFFBF2", "#E3D8C8", 4.5)
    if name == "moon":
        return (f'<path d="M 18 -30 A 34 34 0 1 0 18 30 A 26 26 0 1 1 18 -30 Z" fill="#F2D492" stroke="#D9A441" stroke-width="4"/>')
    if name == "rainbow":
        return "".join(smooth_line([(-30 + i*7, 18), (-22 + i*7, -16), (0, -28 + i*6), (22 - i*7, -16), (30 - i*7, 18)],
                                   c, 6) for i, c in enumerate(["#E8A9B8", "#F2C49B", "#A8C4D4"]))
    if name == "mushroom":
        return (smooth_shape([(-28, 2), (-20, -24), (20, -24), (28, 2)], "#E88A7C", "#D9766A", 4.5)
                + smooth_shape([(-10, 2), (10, 2), (13, 30), (-13, 30)], "#FFF3E2", "#E3D8C8", 4.5)
                + "".join(f'<circle cx="{x}" cy="{y}" r="4.5" fill="#FFF3E2"/>' for x, y in [(-14, -12), (6, -18), (16, -6)]))
    if name == "icecream":
        return (smooth_shape([(-16, 4), (16, 4), (0, 38)], "#F2C49B", "#D9A441", 4.5)
                + smooth_shape(ellipse_pts(0, -14, 22, 20), "#F6DCE2", "#E8A9B8", 4.5)
                + smooth_shape(ellipse_pts(0, -36, 8, 8), "#E88A9A", "#D9768A", 4))
    if name == "butterfly":
        return (smooth_shape(ellipse_pts(-16, -10, 16, 11, rot=-32), "#D8C8F0", "#B8A8D8", 4)
                + smooth_shape(ellipse_pts(16, -10, 16, 11, rot=32), "#D8C8F0", "#B8A8D8", 4)
                + smooth_shape(ellipse_pts(-13, 12, 13, 9, rot=28), "#F2C8D8", "#E8A9B8", 4)
                + smooth_shape(ellipse_pts(13, 12, 13, 9, rot=-28), "#F2C8D8", "#E8A9B8", 4)
                + smooth_line([(0, -18), (0, 20)], "#8A7A9A", 6))
    if name == "stocking":
        return (smooth_shape([(-16, -36), (16, -36), (16, 8), (34, 22), (30, 40), (6, 42), (-16, 26)],
                             rng.choice(["#D98A7C", "#A8BC96", "#E8A9B8"]), "#C47A6E", 4.5)
                + smooth_shape([(-18, -42), (18, -42), (18, -26), (-18, -26)], "#FFF6E8", "#E3D8C8", 4)
                + star_path(0, 2, 11, "#F2D492"))
    if name == "bheart":
        gid = f"bh{rng.randrange(10**8)}"
        return (f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">'
                f'<stop offset="0%" stop-color="#D9A679"/><stop offset="55%" stop-color="#A67C52"/>'
                f'<stop offset="100%" stop-color="#7A5238"/></linearGradient></defs>'
                f'<path d="M 0 30 C -34 4 -30 -26 -13 -28 C -4 -29 0 -22 0 -16 '
                f'C 0 -22 4 -29 13 -28 C 30 -26 34 4 0 30 Z" fill="url(#{gid})" '
                f'stroke="#8A6248" stroke-width="4" stroke-linejoin="round"/>')
    if name == "bone":
        return (smooth_shape([(-34, -12), (-20, -22), (-8, -12), (22, -12), (34, -22), (44, -10),
                              (36, 0), (44, 12), (34, 22), (20, 12), (-10, 12), (-22, 22), (-34, 12), (-26, 0)],
                             "#FFF3D2", "#E3C9A8", 4.5))
    if name == "dots":
        return "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}"/>'
                       for x, y, r, c in [(-16, 6, 4.5, "#C98A4B"), (2, -8, 3.5, "#5E8A5A"), (18, 8, 4, "#E8A85C")])
    if name == "sparkle":
        return smooth_line([(0, -16), (0, 16)], "#E3C9A8", 5) + smooth_line([(-16, 0), (16, 0)], "#E3C9A8", 5)
    return star_path(0, 0, 22, a[0], rot=8)


def layout_v3(brief, pal, seed):
    """错行网格排版:大小基本一致,边缘半个头,填空在间隙。"""
    rng = random.Random(seed)
    pool = brief["main_motifs"]
    combos = []
    for i in range(64):
        base = dict(pool[i % len(pool)])
        if i >= len(pool):
            base["fill"] = pal["fills"][(i * 3 + 1) % len(pal["fills"])]
            base["stroke"] = pal["strokes"][(i * 3 + 1) % len(pal["strokes"])]
            accs = [m.get("accessory", "none") for m in pool]
            base["accessory"] = accs[(i * 5 + 2) % len(accs)]
            base["face"] = FACES[(i * 3) % len(FACES)]
        if brief.get("calico"):
            base["calico"] = i % 2 == 0
        combos.append(base)
    rng.shuffle(combos)
    mains = []
    col_step, row_step = 356, 358
    row, y = 0, 40
    idx = 0
    while y < H + 120:
        offset = 176 if row % 2 else 0
        x = -70 + offset
        while x < W + 90:
            spec = dict(combos[idx % len(combos)])
            if mains and spec["fill"] == mains[-1]["spec"]["fill"]:
                spec = dict(combos[(idx + 7) % len(combos)])
            mains.append({"spec": spec,
                          "x": x + rng.uniform(-42, 42), "y": y + rng.uniform(-34, 34),
                          "scale": rng.uniform(1.3, 1.44),
                          "rot": rng.uniform(-8, 8) if idx % 5 else rng.uniform(-22, 22),
                          "radius": 132})
            idx += 1
            x += col_step
        row += 1
        y += row_step
    fillers = []
    names = list(brief["fillers"])
    head=[n for n in names if "heart" in n or n in ("meteor","snowflake","musicnote","pawprint")]
    rest=[n for n in names if n not in head]; rng.shuffle(rest); names=head+rest
    fi = 0
    for gy in range(220, H, 358):
        for gx in range(120, W, 356):
            for _ in range(2):
                fx = gx + rng.uniform(-95, 95); fy = gy + rng.uniform(-95, 95)
                if any((fx - m["x"]) ** 2 + (fy - m["y"]) ** 2 < 150 ** 2 for m in mains):
                    continue
                fillers.append({"name": names[fi % len(names)], "x": fx, "y": fy,
                                "scale": rng.uniform(1.0, 1.3), "rot": rng.uniform(-18, 18)})
                fi += 1
    small = ["star", "star", "dots", "sparkle", "bow", "star"]
    tries = 0
    added = 0
    while added < 95 and tries < 4000:
        tries += 1
        fx = rng.uniform(30, W - 30); fy = rng.uniform(30, H - 30)
        if any((fx - m["x"]) ** 2 + (fy - m["y"]) ** 2 < 132 ** 2 for m in mains):
            continue
        if any((fx - f["x"]) ** 2 + (fy - f["y"]) ** 2 < 64 ** 2 for f in fillers):
            continue
        if any(min(abs(fx - f["x"]), UNIT_W - abs(fx - f["x"])) ** 2 + min(abs(fy - f["y"]), UNIT_H - abs(fy - f["y"])) ** 2 < 110 ** 2 for f in fillers):
            continue
        fillers.append({"name": small[added % len(small)], "x": fx, "y": fy,
                        "scale": rng.uniform(0.6, 0.95), "rot": rng.uniform(-20, 20)})
        added += 1
    return mains, fillers, rng


def foreground_svg_v3(brief, pal, mains, fillers, rng):
    parts = []
    for f in fillers:
        parts.append(f'<g transform="translate({f["x"]:.0f} {f["y"]:.0f}) rotate({f["rot"]:.0f}) '
                     f'scale({f["scale"]:.2f})">{filler_v3(f["name"], pal, rng)}</g>')
    for m in mains:
        parts.append(f'<g transform="translate({m["x"]:.0f} {m["y"]:.0f}) rotate({m["rot"]:.1f}) '
                     f'scale({m["scale"]:.2f})">{cat_head_v3(m["spec"], pal, rng)}</g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
            f'<g id="layer-top-foreground-transparent">{"".join(parts)}</g></svg>')



# ---------------- v4:大重复单元(按参考图结构) ----------------
# 参考图结构:较大的重复单元(约半宽×四分之一高),单元内 8+ 只形状各异的猫头
# (宽扁/竖耳/小歪头/大头,描边粗细与胡须每只不同)+ 大量小元素,错落排布非行行对齐,
# 整图重复该单元。线条有收笔:胡须与描边末端收尖。
HEAD_SHAPES = {
    # 圆耳头形:耳朵是圆弧小山包,禁止尖角(定稿圆润规则)
    "wide": [(-58, -38), (-56, -50), (-46, -56), (-36, -48), (-24, -38), (8, -36),
             (34, -40), (42, -50), (52, -54), (60, -44), (62, -32), (74, -10),
             (72, 20), (54, 44), (22, 55), (-16, 56), (-50, 46), (-72, 24), (-74, -6), (-64, -28)],
    "upright": [(-52, -44), (-50, -60), (-40, -68), (-30, -60), (-24, -46), (-4, -42),
                (20, -46), (28, -60), (40, -66), (50, -56), (52, -42), (62, -14),
                (62, 22), (48, 48), (20, 57), (-12, 58), (-42, 50), (-62, 26), (-64, -10)],
    "round": [(-54, -40), (-52, -54), (-42, -60), (-32, -52), (-20, -44), (18, -44),
              (30, -54), (42, -58), (52, -50), (56, -38), (68, -6), (62, 30),
              (38, 52), (0, 60), (-36, 54), (-60, 34), (-70, 0), (-62, -30)],
    "flat": [(-64, -26), (-60, -38), (-50, -42), (-40, -34), (-32, -28), (4, -28),
             (34, -32), (44, -40), (54, -40), (62, -30), (70, -18), (76, 10),
             (62, 36), (32, 50), (-8, 54), (-44, 48), (-70, 30), (-78, 4), (-72, -14)],
}


def cat_head_v4(spec, pal, rng):
    fill, line = spec["fill"], spec["stroke"]
    pts = HEAD_SHAPES_NEW.get(spec.get("shape")) or HEAD_SHAPES.get(spec.get("shape","wide"), HEAD_SHAPES["wide"])
    ow = spec.get("outline_w", 6.4)
    s = []
    ear_y = {"upright": -62, "flat": -28, "round": -46}.get(spec.get("shape"), -44)
    s.append(smooth_shape(ellipse_pts(-44, ear_y, 9, 12, rot=-14), "#F2C4CE", "#F2C4CE", 3))
    s.append(smooth_shape(ellipse_pts(44, ear_y, 9, 12, rot=14), "#F2C4CE", "#F2C4CE", 3))
    s.append(smooth_shape(pts, fill, line, ow))
    if spec.get("marking"):
        s.append(_patches(pts, spec["marking"], rng))
        s.append(smooth_shape(pts, "none", line, ow).replace('fill="none"', 'fill="none" fill-opacity="0"'))
    if spec.get("calico"):
        patch_sets = [
            [(-44, -26, 30, 22, "#E8A85C", -16), (46, -22, 26, 20, "#9A6A4E", 12), (56, 24, 18, 14, "#E8A85C", 8)],
            [(44, -28, 28, 21, "#E8A85C", 14), (-48, -20, 24, 19, "#9A6A4E", -10), (-56, 26, 17, 13, "#9A6A4E", -6)],
            [(-20, -34, 26, 18, "#9A6A4E", -6), (52, 18, 20, 16, "#E8A85C", 10), (-58, 22, 16, 13, "#E8A85C", -8)],
        ]
        s.append(_patches(pts, rng.choice(patch_sets), rng))
        s.append(smooth_shape(pts, "none", line, ow).replace('fill="none"', 'fill="none" fill-opacity="0"'))
    if spec.get("tabby"):  # 狸花纹:额头+脸颊短条纹
        for (x1, y1, x2, y2) in [(-18, -42, -14, -26), (0, -46, 0, -28), (18, -42, 14, -26),
                                 (-58, -8, -44, -4), (-58, 10, -44, 12), (58, -8, 44, -4), (58, 10, 44, 12)]:
            s.append(tapered_line(x1, y1, x2, y2, "#8A7A6E", rng, w0=5.5))
    # 胡须:粗细/颜色每只不同,末端收尖(tapered)
    ww = spec.get("whisker_w", 5.5)
    wc = spec.get("whisker_light", "#C9B8A8")  # 胡须每只不同浅色
    for (y1, y2) in [(-6, -14), (6, 4), (18, 22)]:
        s.append(tapered_line(-58, y1, -86, y2, wc, rng, w0=ww + 1.6))
        s.append(tapered_line(58, y1, 86, y2, wc, rng, w0=ww + 1.6))
    face = spec.get("face", "happy")
    if face == "sleepy":
        s.append(smooth_line([(-36, 2), (-26, 9), (-16, 2)], line, 5))
        s.append(smooth_line([(16, 2), (26, 9), (36, 2)], line, 5))
    elif face == "glasses":
        for cx in (-26, 26):
            s.append(smooth_shape(ellipse_pts(cx, 4, 17, 17), "none", "#EFA9C0", 5).replace(
                'fill="none"', 'fill="none" fill-opacity="0"'))
            s.append(f'<circle cx="{cx}" cy="4" r="4.6" fill="{line}"/>')
        s.append(smooth_line([(-9, 2), (0, -2), (9, 2)], "#EFA9C0", 4.5))
    else:
        s.append(f'<circle cx="-25" cy="4" r="4.8" fill="{line}"/><circle cx="25" cy="4" r="4.8" fill="{line}"/>')
    if face == "o":
        s.append(smooth_shape(ellipse_pts(0, 22, 6, 7), "none", line, 4.2).replace(
            'fill="none"', 'fill="none" fill-opacity="0"'))
    elif face == "tongue":
        s.append(smooth_shape([(-8, 16), (0, 21), (8, 16), (6, 30), (0, 33), (-6, 30)],
                              "#F6B8C4", "#D98CA6", 3.8))
    else:
        s.append(smooth_line([(-9, 17), (-4.5, 23), (0, 18), (4.5, 23), (9, 17)], line, 4.2))
    s.append(f'<circle cx="-44" cy="22" r="8.5" fill="#F2A9B8" opacity="0.55"/>'
             f'<circle cx="44" cy="22" r="8.5" fill="#F2A9B8" opacity="0.55"/>')
    acc = spec.get("accessory", "none")
    if acc == "santa":
        s.append(f'<g transform="translate(8 -26) scale(0.8)">{accessory_svg("santa", pal, rng)}</g>')
    elif acc == "bow":
        s.append(accessory_svg("bow", pal, rng))
    elif acc == "star":
        s.append(star_path(38, -44, 17, "#E3B34E", rot=10))
    elif acc == "holly":
        s.append(smooth_shape(ellipse_pts(-52, -44, 20, 11, rot=-30), "#5E8A5A", "#4E7D4A", 4))
        s.append(smooth_shape(ellipse_pts(-24, -50, 20, 11, rot=24), "#7FA876", "#4E7D4A", 4))
        s.append(f'<circle cx="-38" cy="-34" r="8" fill="#C45A52"/><circle cx="-26" cy="-28" r="7" fill="#C45A52"/>')
    elif acc in ("birthday", "party"):
        s.append(f'<g transform="translate(0 -14)">{accessory_svg(acc, pal, rng)}</g>')
    elif acc == "flower":
        s.append(accessory_svg("flower", pal, rng))
    elif acc == "bib":
        s.append(smooth_shape([(-40,34),(40,34),(30,72),(0,86),(-30,72)],"#F6B8C8","#E08AA0",4.5))
        s.append(smooth_shape(heart_pts(0,58,16),"#FFFFFF","#E08AA0",3.5))
        s.append('<circle cx="0" cy="40" r="10" fill="#F2C879" stroke="#C98F3A" stroke-width="4"/><circle cx="0" cy="44" r="3" fill="#8A6A3A"/>')
    elif acc == "goldbell":
        s.append(smooth_line([(-42,36),(0,52),(42,36)],"#C45A52",10))
        s.append('<circle cx="0" cy="62" r="17" fill="#F2C879" stroke="#C98F3A" stroke-width="4.5"/><circle cx="0" cy="68" r="4" fill="#8A6A3A"/>')
        s.append(smooth_line([(-12,58),(12,58)],"#C98F3A",4))
    elif acc == "antlers":  # 鹿角
        for sx in (-1, 1):
            s.append(smooth_line([(sx*34, -52), (sx*48, -84), (sx*44, -104)], "#A67C52", 7))
            s.append(smooth_line([(sx*44, -78), (sx*62, -88)], "#A67C52", 6))
            s.append(smooth_line([(sx*46, -94), (sx*60, -108)], "#A67C52", 6))
        s.append(f'<circle cx="0" cy="-52" r="8" fill="#C45A52"/>')
    elif acc == "treehat":  # 圣诞树帽
        s.append(smooth_shape([(-30, -44), (-18, -72), (18, -72), (30, -44)], "#7FA876", "#5E8A5A", 4.5))
        s.append(smooth_shape([(-22, -68), (0, -98), (22, -68)], "#8AB884", "#5E8A5A", 4.5))
        s.append(star_path(0, -104, 12, "#E3B34E"))
        s.append('<circle cx="-12" cy="-58" r="5" fill="#E8A9B8"/><circle cx="12" cy="-62" r="5" fill="#F2D492"/>')
    elif acc == "elf":  # 精灵帽
        s.append(smooth_shape([(-34, -46), (-20, -84), (10, -96), (34, -78), (30, -46)], "#8AB884", "#5E8A5A", 5))
        s.append(smooth_shape(ellipse_pts(0, -46, 38, 11), "#C45A52", "#A84A44", 4))
        s.append(smooth_shape(ellipse_pts(34, -80, 11, 11), "#F2D492", "#D9A441", 4))
    elif acc == "snowman":  # 雪人帽
        s.append(smooth_shape([(-26, -82), (26, -82), (26, -50), (-26, -50)], "#6E5A52", "#5E4A42", 5))
        s.append(smooth_shape(ellipse_pts(0, -48, 42, 10), "#6E5A52", "#5E4A42", 4))
        s.append(smooth_line([(-26, -60), (26, -60)], "#C45A52", 9))
    elif acc == "scarf":  # 咖色围巾
        sc = spec.get("scarf_c", "#A67C52")
        s.append(smooth_shape([(-56, 44), (-30, 60), (30, 60), (56, 44), (50, 66), (0, 78), (-50, 66)], sc, sc, 5))
        s.append(smooth_shape([(30, 62), (52, 56), (60, 100), (38, 106)], sc, sc, 5))
        s.append(smooth_line([(40, 100), (40, 112)], sc, 5))
        s.append(smooth_line([(52, 98), (52, 110)], sc, 5))
    return "".join(s)


HEAD_SHAPES.update({
    "fluffy": [(-48, -54), (-64, -36), (-58, -18), (-72, 2), (-58, 20), (-64, 38), (-40, 52),
               (-14, 60), (20, 58), (46, 50), (62, 34), (54, 16), (70, -4), (56, -24),
               (62, -42), (42, -56), (16, -44), (-22, -44)],
    "long": [(-40, -60), (-54, -30), (-58, 8), (-46, 42), (-20, 62), (16, 64),
             (44, 50), (58, 16), (54, -24), (40, -58), (16, -46), (-18, -46)],
    "pointy": [(-46, -50), (-44, -66), (-34, -74), (-24, -64), (-16, -48), (16, -48),
               (24, -64), (36, -72), (46, -62), (48, -46), (58, -20), (62, 18),
               (50, 46), (24, 58), (-10, 60), (-40, 52), (-62, 26), (-64, -12)],
})
UNIT_W, UNIT_H = 720, 1280
# 单元内 12 只猫:位置错落、形状/大小/描边/胡须各异(原创排布,学结构不抄位置)

HEAD_SHAPES_NEW = {
 "bean": [(-52,-22),(-46,-56),(-24,-42),(24,-42),(46,-56),(54,-20),(56,18),(36,46),(0,54),(-36,46),(-56,18)],
 "puffcheek": [(-50,-26),(-42,-58),(-20,-44),(20,-44),(42,-58),(52,-24),(62,10),(46,40),(16,52),(-16,52),(-48,38),(-62,8)],
 "longface": [(-48,-30),(-40,-62),(-18,-46),(18,-46),(40,-62),(50,-28),(52,20),(34,50),(0,58),(-34,50),(-52,20)],
 "flop": [(-52,-24),(-48,-58),(-24,-44),(16,-44),(40,-52),(56,-38),(58,4),(42,42),(10,54),(-24,50),(-52,34),(-60,-2)],
 "tuft": [(-54,-20),(-56,-54),(-38,-64),(-22,-44),(22,-44),(38,-64),(56,-54),(54,-20),(56,18),(34,46),(0,54),(-34,46),(-56,18)],
 "heartface": [(-50,-26),(-42,-58),(-20,-44),(20,-44),(42,-58),(52,-24),(54,14),(32,46),(0,58),(-32,46),(-54,14)],
 "squircle": [(-54,-28),(-46,-58),(-20,-44),(20,-44),(46,-58),(56,-26),(58,22),(40,48),(0,54),(-40,48),(-58,22)],
 "dumpling": [(-46,-30),(-52,-66),(-26,-50),(26,-50),(52,-66),(46,-30),(54,12),(36,44),(0,52),(-36,44),(-54,12)],
 "pear": [(-48,-28),(-40,-60),(-18,-44),(20,-44),(42,-58),(52,-26),(60,14),(42,44),(0,54),(-42,44),(-60,14)],
 "widecheek": [(-56,-22),(-48,-54),(-22,-42),(22,-42),(48,-54),(58,-20),(62,16),(42,44),(0,50),(-42,44),(-62,16)],
 "chin": [(-50,-28),(-42,-60),(-18,-46),(18,-46),(42,-60),(52,-26),(54,16),(30,48),(0,56),(-30,48),(-54,16)],
 "cloudface": [(-52,-24),(-44,-56),(-22,-44),(0,-50),(22,-44),(44,-56),(54,-22),(60,8),(46,36),(20,52),(-6,46),(-32,52),(-52,32),(-60,4)],
 "longhair": [(-48,-30),(-42,-62),(-20,-46),(20,-46),(42,-62),(50,-28),(60,2),(54,32),(32,52),(0,58),(-32,52),(-54,32),(-60,2)],
 "persian": [(-50,-28),(-44,-58),(-20,-44),(20,-44),(44,-58),(52,-26),(60,6),(50,36),(26,52),(0,56),(-26,52),(-50,36),(-60,6)],
 "fox": [(-56,-20),(-58,-66),(-30,-44),(-12,-52),(12,-52),(30,-44),(58,-66),(56,-20),(62,12),(40,48),(0,62),(-40,48),(-62,12)],
 "fox2": [(-52,-24),(-50,-62),(-26,-42),(-10,-50),(10,-50),(26,-42),(50,-62),(52,-24),(58,14),(36,50),(0,60),(-36,50),(-58,14)],
 "garfield": [(-52,-24),(-46,-54),(-22,-42),(22,-42),(46,-54),(54,-22),(60,8),(48,38),(22,52),(-8,56),(-38,50),(-56,30),(-60,2)],
}

UNIT_CATS = [
    # x, y, scale, rot, shape, fill, stroke, outline_w, whisker_w, whisker_c, face, accessory, calico
    (150, 150, 1.28, -4, "wide", "#EDEEF2", "#4E7D3A", 7.5, 6.5, "#4E7D3A", "o", "none", False),
    (445, 125, 1.12, 3, "upright", "#F2C4CE", "#8A5A44", 6.0, 7.5, "#E88AA6", "happy", "bow", False),
    (655, 255, 1.22, 7, "flat", "#FFF6E8", "#B07A3A", 5.6, 4.5, "#B07A3A", "happy", "holly", True),
    (95, 445, 0.98, -21, "round", "#F6D8C8", "#B98A5E", 5.2, 3.8, "#B98A5E", "sleepy", "none", False),
    (345, 415, 1.32, -2, "flat", "#CBD2B4", "#5E4630", 7.8, 4.2, "#5E4630", "happy", "star", False),
    (595, 545, 1.14, -5, "wide", "#FFFFFF", "#B9BDC4", 5.4, 4.5, "#B9BDC4", "glasses", "none", False),
    (185, 715, 1.5, 4, "wide", "#D8DFC0", "#4E4630", 8.6, 7.0, "#4E4630", "happy", "star", False),
    (515, 775, 1.18, -9, "round", "#F7E3C3", "#E8B88A", 5.0, 6.0, "#E8B88A", "tongue", "party", False),
    (125, 995, 1.24, 8, "wide", "#FFF6E8", "#A84A44", 6.4, 5.5, "#A84A44", "happy", "santa", True),
    (435, 1035, 1.3, -3, "upright", "#F2C4CE", "#8A5A44", 6.2, 7.0, "#E88AA6", "o", "holly", False),
    (660, 1145, 1.05, 15, "round", "#EDEEF2", "#4E7D3A", 6.8, 5.5, "#4E7D3A", "sleepy", "bow", False),
    (260, 1225, 1.2, -7, "flat", "#FFF8EE", "#B07A3A", 5.8, 4.5, "#B07A3A", "happy", "santa", True),
]



UNIT_BEARS = [
    # x,y,scale,rot,shape,fill,stroke,outline_w,ear_in,face,accessory,scarf_c
    (150, 150, 1.28, -4, "round", "#F6DCE2", "#C48A9A", 6.2, "#F2B8C6", "happy", "santa", "#A67C52"),
    (445, 125, 1.12, 3, "fluffy", "#F2C8D4", "#B98A7C", 5.6, "#E8A9B8", "tongue", "bow", "#D98A7C"),
    (655, 255, 1.22, 7, "flat", "#FBE8EC", "#C4A0A8", 5.2, "#F2C8D4", "sleepy", "none", "#A8BC96"),
    (95, 445, 0.98, -21, "round", "#F6D8C8", "#B98A5E", 5.0, "#F2B8A8", "sleepy", "star", "#E8A9B8"),
    (345, 415, 1.32, -2, "round", "#F2B8C6", "#A87A8A", 6.6, "#E89AB0", "happy", "scarf", "#A67C52"),
    (595, 545, 1.14, -5, "flat", "#FFF0F2", "#C4B0B4", 5.0, "#F6DCE2", "glasses", "none", "#D98A7C"),
    (185, 715, 1.5, 4, "round", "#E8A9B8", "#9A6A7C", 7.0, "#D98AA6", "tongue", "star", "#E3B34E"),
    (515, 775, 1.18, -9, "fluffy", "#F7E3DC", "#C49A8A", 5.2, "#F2C8B8", "happy", "holly", "#A8BC96"),
    (125, 995, 1.24, 8, "round", "#F6DCE2", "#B98A9A", 5.8, "#F2B8C6", "happy", "scarf", "#8A6A52"),
    (435, 1035, 1.3, -3, "fluffy", "#F2C8D4", "#A87A8A", 5.8, "#E8A9B8", "o", "bow", "#D98A7C"),
    (660, 1145, 1.05, 15, "round", "#FBE3E8", "#C48A9A", 5.8, "#F2C8D4", "sleepy", "none", "#A8C4D4"),
    (260, 1225, 1.2, -7, "flat", "#F6D0DA", "#B98A7C", 5.4, "#E8A9B8", "happy", "santa", "#A67C52"),
]


def bear_head_v4(spec, pal, rng):
    fill, line = spec["fill"], spec["stroke"]
    pts = HEAD_SHAPES[spec.get("shape", "round")]
    ow = spec.get("outline_w", 6.0)
    s = []
    for cx in (-52, 52):  # 圆耳朵
        s.append(smooth_shape(ellipse_pts(cx, -48, 24, 24), fill, line, ow))
        s.append(smooth_shape(ellipse_pts(cx, -48, 12, 12), spec.get("ear_in", "#F2B8C6"),
                              spec.get("ear_in", "#F2B8C6"), 3))
    s.append(smooth_shape(pts, fill, line, ow))
    # 口鼻
    s.append(smooth_shape(ellipse_pts(0, 26, 30, 22), "#FFF6EE", "#FFF6EE", 3))
    s.append(smooth_shape(ellipse_pts(0, 16, 11, 8), "#8A5A52", "#8A5A52", 3))
    face = spec.get("face", "happy")
    if face == "sleepy":
        s.append(smooth_line([(-36, -2), (-26, 5), (-16, -2)], line, 5))
        s.append(smooth_line([(16, -2), (26, 5), (36, -2)], line, 5))
    elif face == "glasses":
        for cx in (-26, 26):
            s.append(smooth_shape(ellipse_pts(cx, 0, 17, 17), "none", "#EFA9C0", 5).replace(
                'fill="none"', 'fill="none" fill-opacity="0"'))
            s.append(f'<circle cx="{cx}" cy="0" r="4.5" fill="{line}"/>')
    else:
        s.append(f'<circle cx="-26" cy="-2" r="5" fill="{line}"/>'
                 f'<circle cx="26" cy="-2" r="5" fill="{line}"/>')
    if face == "tongue":
        s.append(smooth_shape(ellipse_pts(0, 42, 10, 12), "#F2A9B8", "#E88AA6", 4))
    elif face == "o":
        s.append(smooth_shape(ellipse_pts(0, 38, 7, 9), "none", line, 4).replace(
            'fill="none"', 'fill="none" fill-opacity="0"'))
    else:
        s.append(smooth_line([(-9, 34), (-4.5, 40), (0, 35), (4.5, 40), (9, 34)], line, 4.2))
    s.append(f'<circle cx="-46" cy="18" r="9" fill="#F2A9B8" opacity="0.6"/>'
             f'<circle cx="46" cy="18" r="9" fill="#F2A9B8" opacity="0.6"/>')
    acc = spec.get("accessory", "none")
    if acc == "santa":
        s.append(f'<g transform="translate(8 -30) scale(0.85)">{accessory_svg("santa", pal, rng)}</g>')
    elif acc == "bow":
        s.append(accessory_svg("bow", pal, rng))
    elif acc == "star":
        s.append(star_path(40, -46, 17, "#E3B34E", rot=10))
    elif acc == "holly":
        s.append(smooth_shape(ellipse_pts(-54, -46, 20, 11, rot=-30), "#5E8A5A", "#4E7D4A", 4))
        s.append(smooth_shape(ellipse_pts(-26, -52, 20, 11, rot=24), "#7FA876", "#4E7D4A", 4))
        s.append(f'<circle cx="-40" cy="-36" r="8" fill="#C45A52"/><circle cx="-28" cy="-30" r="7" fill="#C45A52"/>')
    elif acc == "scarf":
        sc = spec.get("scarf_c", "#A67C52")
        s.append(smooth_shape([(-56, 48), (-30, 64), (30, 64), (56, 48), (50, 70), (0, 82), (-50, 70)], sc, sc, 5))
        s.append(smooth_shape([(30, 66), (52, 60), (60, 104), (38, 110)], sc, sc, 5))
    return "".join(s)



def heart_pts(cx, cy, r):
    return [(cx,cy+r*0.9),(cx-r,cy),(cx-r*0.9,cy-r*0.7),(cx-r*0.4,cy-r),(cx,cy-r*0.45),
            (cx+r*0.4,cy-r),(cx+r*0.9,cy-r*0.7),(cx+r,cy)]

def motif_big(kind, pal):
    s=[]
    if kind=="star":
        s.append(star_path(0,0,44,"#F2C879"))
        s.append(star_path(0,0,62,"none"))
        s.append('<circle cx="-16" cy="-6" r="5" fill="#8A6A3A"/><circle cx="16" cy="-6" r="5" fill="#8A6A3A"/>')
        s.append(smooth_line([(-10,10),(0,18),(10,10)],"#8A6A3A",4.5))
        s.append('<circle cx="-30" cy="8" r="8" fill="#F2A9B8" opacity="0.7"/><circle cx="30" cy="8" r="8" fill="#F2A9B8" opacity="0.7"/>')
    elif kind=="bell":
        s.append(smooth_shape([(-38,28),(-34,-18),(-14,-42),(14,-42),(34,-18),(38,28)],"#F2C879","#C98F3A",5))
        s.append(smooth_shape(ellipse_pts(0,34,44,13),"#E8A94E","#C98F3A",5))
        s.append('<circle cx="0" cy="52" r="11" fill="#C45A52" stroke="#A84A44" stroke-width="4"/>')
        s.append('<circle cx="0" cy="-50" r="10" fill="#C45A52" stroke="#A84A44" stroke-width="4"/>')
        s.append(smooth_line([(-24,-6),(-10,4),(4,-6),(18,4)],"#FFF3D6",5))
    elif kind=="snow":
        for a in range(6):
            import math
            dx,dy=math.cos(a*math.pi/3),math.sin(a*math.pi/3)
            s.append(smooth_line([(dx*12,dy*12),(dx*54,dy*54)],"#A8C8E0",8))
            for t in (0.55,0.8):
                bx,by=dx*54*t,dy*54*t
                for da in (0.7,-0.7):
                    ex=bx+math.cos(a*math.pi/3+da)*20; ey=by+math.sin(a*math.pi/3+da)*20
                    s.append(smooth_line([(bx,by),(ex,ey)],"#A8C8E0",6))
        s.append('<circle cx="0" cy="0" r="13" fill="#DCEFF8" stroke="#A8C8E0" stroke-width="4"/>')
    elif kind.startswith("pug"):
        _v=int(kind[3:]) if len(kind)>3 else 0
        _fills=["#F0D8B8","#F6C8D8","#E8D8C8","#F8E0C0","#EAD0B8"]
        _hats=["#C45A52","#7A9A6A","#E88AA0","#8AB8D8","#E0A94E"]
        # 参考:米黄圆脸,黑耳朵黑口鼻,额头皱纹
        s.append(smooth_shape(ellipse_pts(-52,-28,20,30,rot=18),"#5A4A3A","#4A3A2A",5))
        s.append(smooth_shape(ellipse_pts(52,-28,20,30,rot=-18),"#5A4A3A","#4A3A2A",5))
        s.append(smooth_shape(ellipse_pts(0,0,58,54),_fills[_v%5],"#C9A87A",5))
        s.append(smooth_line([(-26,-34),(0,-28),(26,-34)],"#C9A87A",5))
        s.append(smooth_shape(ellipse_pts(0,26,30,24),"#6A5A4A","#5A4A3A",4.5))
        s.append(smooth_shape(ellipse_pts(0,16,13,9),"#3A2E24","#3A2E24",3))
        s.append(smooth_line([(0,25),(0,34)],"#3A2E24",4.5))
        s.append('<circle cx="-26" cy="-8" r="7" fill="#3A2E24"/><circle cx="26" cy="-8" r="7" fill="#3A2E24"/>')
        s.append('<circle cx="-44" cy="18" r="9" fill="#F6B8C8" opacity="0.7"/><circle cx="44" cy="18" r="9" fill="#F6B8C8" opacity="0.7"/>')
        s.append(smooth_shape([(-24,-52),(10,-64),(30,-44),(12,-34),(-16,-38)],_hats[_v%5],"#8A6A5A",4.5))
        s.append('<circle cx="32" cy="-42" r="9" fill="#FFF6EA"/>')
    elif kind.startswith("dal"):
        _v=int(kind[3:]) if len(kind)>3 else 0
        # 参考:白脸黑斑,垂耳带斑
        s.append(smooth_shape(ellipse_pts(-54,-16,20,38,rot=14),"#FFFFFF","#8A8A8A",5))
        s.append(smooth_shape(ellipse_pts(54,-16,20,38,rot=-14),"#FFFFFF","#8A8A8A",5))
        s.append('<circle cx="-56" cy="-30" r="9" fill="#3A3A3A"/><circle cx="58" cy="2" r="8" fill="#3A3A3A"/><circle cx="-50" cy="12" r="7" fill="#3A3A3A"/>')
        s.append(smooth_shape(ellipse_pts(0,0,56,54),"#FFFFFF","#8A8A8A",5))
        s.append('<circle cx="-34" cy="-34" r="10" fill="#3A3A3A"/><circle cx="38" cy="-20" r="8" fill="#3A3A3A"/><circle cx="30" cy="34" r="9" fill="#3A3A3A"/><circle cx="-40" cy="26" r="7" fill="#3A3A3A"/>')
        s.append(smooth_shape(ellipse_pts(0,28,24,18),"#F6E8E0","#D8B8A8",4))
        s.append(smooth_shape(ellipse_pts(0,20,11,8),"#3A3A3A","#3A3A3A",3))
        s.append('<circle cx="-24" cy="-10" r="7" fill="#3A3A3A"/><circle cx="24" cy="-10" r="7" fill="#3A3A3A"/>')
        s.append('<circle cx="-42" cy="16" r="9" fill="#F6B8C8" opacity="0.7"/><circle cx="42" cy="16" r="9" fill="#F6B8C8" opacity="0.7"/>')
    elif kind.startswith("bearx"):
        _v=int(kind[-1])
        def fluffy(cx,cy,rx,ry,fill,stroke):
            pts=[];import math as _m
            for i in range(30):
                a=i/30*2*_m.pi; w=1+0.04*_m.sin(a*8+cx)
                pts.append((cx+rx*w*_m.cos(a),cy+ry*w*_m.sin(a)))
            return smooth_shape(pts,fill,stroke,4.5)
        # 正面熊基础:双圆耳+毛茸脸+口鼻
        s.append(fluffy(-46,-44,22,22,"#F6C8C8","#C48888"));s.append(fluffy(46,-44,22,22,"#F6C8C8","#C48888"))
        s.append('<circle cx="-46" cy="-44" r="10" fill="#FBDCE0"/><circle cx="46" cy="-44" r="10" fill="#FBDCE0"/>')
        s.append(fluffy(0,4,62,54,"#F6C8C8","#C48888"))
        s.append(fluffy(0,28,27,21,"#FFF0EA","#E8C0B8"))
        s.append(smooth_shape(ellipse_pts(0,18,11,8),"#B87A7A","#96605A",3.5))
        s.append(smooth_line([(0,26),(0,34),(-9,40)],"#96605A",4));s.append(smooth_line([(0,34),(9,40)],"#96605A",4))
        s.append('<circle cx="-42" cy="24" r="9" fill="#F6A8BC" opacity="0.8"/><circle cx="42" cy="24" r="9" fill="#F6A8BC" opacity="0.8"/>')
        if _v in (0,3):  # 贝雷帽闭眼
            s.append(smooth_shape([(-64,-30),(-50,-56),(-6,-66),(38,-56),(50,-34),(16,-26),(-34,-24)],"#FBDCE0","#D8A8B0",4.5))
            s.append(smooth_shape(ellipse_pts(-40,-46,14,11,rot=-24),"#F68AA8","#E06A8A",4))
            s.append(smooth_line([(-38,-2),(-27,5),(-16,-2)],"#8A5A5A",4.5));s.append(smooth_line([(16,-2),(27,5),(38,-2)],"#8A5A5A",4.5))
        elif _v in (1,4):  # 蝴蝶结星星眼
            s.append(smooth_shape([(-6,-56),(-38,-76),(-54,-54),(-34,-40),(-8,-46)],"#F68AA8","#E06A8A",4.5))
            s.append(smooth_shape([(6,-56),(38,-76),(54,-54),(34,-40),(8,-46)],"#F68AA8","#E06A8A",4.5))
            s.append('<circle cx="0" cy="-54" r="10" fill="#E85A7A"/>')
            s.append(star_path(-27,-8,14,"#FFF6EA"));s.append(star_path(27,-8,14,"#FFF6EA"))
        else:  # 草莓发卡眨眼
            s.append(smooth_shape(ellipse_pts(40,-52,16,13,rot=18),"#F68AA8","#E06A8A",4))
            s.append(smooth_shape([(28,-62),(40,-76),(52,-60),(40,-54)],"#9AC8A8","#7AAA8A",3.5))
            s.append(smooth_line([(-38,-4),(-27,2),(-16,-4)],"#8A5A5A",4.5))
            s.append('<circle cx="27" cy="-6" r="6" fill="#5A3A3A"/>')
            s.append(smooth_shape([(-58,-20),(-30,-30),(30,-30),(58,-20),(52,-6),(-52,-6)],"#F6A8BC","#E08AA0",4))
    elif kind=="strawhalf":
        s.append(smooth_shape([(-44,-30),(44,-30),(30,30),(0,58),(-30,30)],"#F68AA8","#E06A8A",5))
        s.append(smooth_shape([(-32,-20),(32,-20),(20,24),(0,44),(-20,24)],"#FBDCE6","#F6C8D8",4))
        s.append(smooth_shape([(-18,-12),(18,-12),(8,16),(0,28),(-8,16)],"#FFF6EA","#FBDCE6",3.5))
        s.append(smooth_shape([(-30,-34),(-10,-48),(0,-36),(12,-50),(30,-34),(10,-26),(-12,-26)],"#7AAA6A","#5E8A4E",4))
    elif kind=="candybig":
        s.append(smooth_shape([(-58,-24),(-30,0),(-58,24),(-44,0)],"#F6C8D8","#E08AA0",4.5))
        s.append(smooth_shape([(58,-24),(30,0),(58,24),(44,0)],"#F6C8D8","#E08AA0",4.5))
        s.append('<circle cx="0" cy="0" r="34" fill="#F68AA8" stroke="#E06A8A" stroke-width="5"/>')
        s.append(smooth_line([(-20,-20),(0,0),(-20,20)],"#FFF6EA",6));s.append(smooth_line([(20,-20),(0,0),(20,20)],"#FFF6EA",6))
    elif kind.startswith("schn"):
        _v=int(kind[4:]) if len(kind)>4 else 0
        _fills=["#D8D8DC","#F2F2F4","#B8BCC2","#E4E6EA","#C8CCD2"]
        # 折耳
        s.append(smooth_shape([(-52,-18),(-58,-52),(-30,-44),(-24,-14)],"#6A6E76","#54585F",5))
        s.append(smooth_shape([(52,-18),(58,-52),(30,-44),(24,-14)],"#6A6E76","#54585F",5))
        s.append(smooth_shape(ellipse_pts(0,-6,56,52),_fills[_v],"#8A8E96",5))
        # 白眉毛
        s.append(smooth_shape(ellipse_pts(-26,-26,18,9,rot=-10),"#FFFFFF","#C8CCD2",3.5))
        s.append(smooth_shape(ellipse_pts(26,-26,18,9,rot=10),"#FFFFFF","#C8CCD2",3.5))
        s.append('<circle cx="-24" cy="-8" r="8" fill="#2E3138"/><circle cx="24" cy="-8" r="8" fill="#2E3138"/>')
        s.append('<circle cx="-27" cy="-11" r="2.8" fill="#FFFFFF"/><circle cx="21" cy="-11" r="2.8" fill="#FFFFFF"/>')
        # 白胡须口鼻
        s.append(smooth_shape([(-34,8),(34,8),(28,48),(0,58),(-28,48)],"#FFFFFF","#C8CCD2",4.5))
        s.append(smooth_shape(ellipse_pts(0,18,14,10),"#2E3138","#2E3138",3))
        s.append(smooth_line([(0,28),(0,38)],"#8A8E96",4.5))
        s.append('<circle cx="-44" cy="10" r="9" fill="#F6C8D8" opacity="0.7"/><circle cx="44" cy="10" r="9" fill="#F6C8D8" opacity="0.7"/>')
        if _v==0:
            s.append(smooth_shape(ellipse_pts(-30,-54,16,11,rot=-24),"#F6A8BC","#E08AA0",4));s.append(smooth_shape(ellipse_pts(2,-58,16,11,rot=24),"#F6A8BC","#E08AA0",4));s.append('<circle cx="-14" cy="-56" r="7" fill="#E88AA0"/>')
        elif _v==1:
            s.append(smooth_shape([(-40,44),(40,44),(34,62),(-34,62)],"#A8C8E8","#84A8CC",4.5))
        elif _v==2:
            s.append('<circle cx="-24" cy="-8" r="17" fill="none" stroke="#8A6A4E" stroke-width="4.5"/><circle cx="24" cy="-8" r="17" fill="none" stroke="#8A6A4E" stroke-width="4.5"/>')
            s.append(smooth_line([(-7,-8),(7,-8)],"#8A6A4E",4.5))
        elif _v==3:
            s.append(star_path(34,-48,15,"#F8D84E"))
        else:
            s.append(smooth_shape(heart_pts(36,-44,15),"#F6A8BC","#E08AA0",4))
    elif kind=="lanyard":
        # 手机挂绳:V形绳+扣+小手机
        s.append(smooth_line([(-44,-58),(0,6),(44,-58)],"#F6C8D8",11))
        s.append(smooth_line([(-44,-58),(0,6),(44,-58)],"#E8A8BC",4))
        s.append('<circle cx="0" cy="10" r="10" fill="#D8D8DC" stroke="#8A8E96" stroke-width="4"/>')
        s.append(smooth_shape([(-24,20),(24,20),(24,64),(-24,64)],"#EDEEF2","#B8BCC6",5))
        s.append('<circle cx="0" cy="36" r="7" fill="#F2C84E"/>')
        s.append(smooth_shape(heart_pts(0,52,12),"#F6E8EE","#D8B8C8",3))
    elif kind=="badge":
        # 圣诞树徽章:圆徽章底+树
        s.append('<circle cx="0" cy="0" r="54" fill="#FFF6EA" stroke="#D8A84E" stroke-width="7"/>')
        s.append(smooth_shape([(0,-40),(26,6),(-26,6)],"#A8C8B8","#84A894",4.5))
        s.append(smooth_shape([(0,-18),(32,30),(-32,30)],"#B8D8C8","#84A894",4.5))
        s.append(star_path(0,-44,13,"#F2C84E"))
        s.append('<circle cx="-12" cy="2" r="5" fill="#E88AA0"/><circle cx="14" cy="14" r="5" fill="#F2C84E"/><circle cx="-4" cy="24" r="5" fill="#E88AA0"/>')
    elif kind.startswith("pig"):
        _v=int(kind[3:]) if len(kind)>3 else 0
        _fills=["#F8C8D8","#FFF0E0","#E8C8A8","#FFFFFF","#F4A8C0"]
        # 大耳朵
        s.append(smooth_shape(ellipse_pts(-48,-34,22,34,rot=24),_fills[_v],"#E08AA0",5))
        s.append(smooth_shape(ellipse_pts(48,-34,22,34,rot=-24),_fills[_v],"#E08AA0",5))
        s.append(smooth_shape(ellipse_pts(-48,-34,12,22,rot=24),"#F28AAA","#E08AA0",3.5))
        s.append(smooth_shape(ellipse_pts(48,-34,12,22,rot=-24),"#F28AAA","#E08AA0",3.5))
        s.append(smooth_shape(ellipse_pts(0,0,58,54),_fills[_v],"#E08AA0",5))
        # 大眼睛萌妹+睫毛
        s.append('<circle cx="-26" cy="-10" r="10" fill="#3A2E34"/><circle cx="26" cy="-10" r="10" fill="#3A2E34"/>')
        s.append('<circle cx="-29" cy="-14" r="3.5" fill="#FFFFFF"/><circle cx="23" cy="-14" r="3.5" fill="#FFFFFF"/>')
        s.append(smooth_line([(-34,-18),(-42,-22)],"#3A2E34",4));s.append(smooth_line([(34,-18),(42,-22)],"#3A2E34",4))
        # 猪鼻子
        s.append(smooth_shape(ellipse_pts(0,18,24,17),"#F6A8BC","#E08AA0",4.5))
        s.append('<ellipse cx="-8" cy="18" rx="4" ry="6" fill="#C46A84"/><ellipse cx="8" cy="18" rx="4" ry="6" fill="#C46A84"/>')
        s.append('<circle cx="-44" cy="14" r="10" fill="#F28AAA" opacity="0.65"/><circle cx="44" cy="14" r="10" fill="#F28AAA" opacity="0.65"/>')
        # 公主皇冠/圣诞帽轮换
        if _v%2==0:
            s.append(smooth_shape([(-20,-52),(-12,-72),(0,-56),(12,-74),(20,-52)],"#F2C879","#D8A84E",4))
            s.append('<circle cx="0" cy="-58" r="5" fill="#E88AA0"/>')
        else:
            s.append(smooth_shape([(-24,-50),(8,-66),(30,-42),(10,-32),(-16,-36)],"#C45A52","#A84A44",4.5))
            s.append('<circle cx="32" cy="-40" r="9" fill="#FFF6EA"/>')
    elif kind=="ginger":
        # 姜饼人:圆头,伸臂,分腿,白糖霜,纽扣
        s.append(smooth_line([(-14,-6),(-46,-22)],"#B87A4E",24));s.append(smooth_line([(14,-6),(46,-22)],"#B87A4E",24))
        s.append(smooth_line([(-10,28),(-26,58)],"#B87A4E",24));s.append(smooth_line([(10,28),(26,58)],"#B87A4E",24))
        s.append(smooth_shape(ellipse_pts(0,8,30,36),"#C98A5A","#A86A3E",5))
        s.append(smooth_shape(ellipse_pts(0,-42,30,28),"#C98A5A","#A86A3E",5))
        s.append('<circle cx="-11" cy="-46" r="4.5" fill="#3A2E24"/><circle cx="11" cy="-46" r="4.5" fill="#3A2E24"/>')
        s.append(smooth_line([(-8,-32),(0,-27),(8,-32)],"#FFF6EA",4.5))
        s.append('<circle cx="-20" cy="-34" r="6" fill="#F6A8BC"/><circle cx="20" cy="-34" r="6" fill="#F6A8BC"/>')
        s.append('<circle cx="0" cy="-2" r="6" fill="#C45A52"/><circle cx="0" cy="16" r="6" fill="#7A9A6A"/><circle cx="0" cy="34" r="6" fill="#F2C879"/>')
        s.append(smooth_line([(-52,-28),(-42,-16)],"#FFF6EA",6));s.append(smooth_line([(52,-28),(42,-16)],"#FFF6EA",6))
        s.append(smooth_line([(-32,52),(-20,64)],"#FFF6EA",6));s.append(smooth_line([(32,52),(20,64)],"#FFF6EA",6))
    elif kind=="easel":
        s.append(smooth_line([(0,-62),(0,58)],"#A67C52",8))
        s.append(smooth_line([(-44,58),(-18,-6)],"#A67C52",8));s.append(smooth_line([(44,58),(18,-6)],"#A67C52",8))
        s.append(smooth_shape([(-46,-52),(46,-52),(46,22),(-46,22)],"#FFFFFF","#C9A87A",5))
        s.append('<circle cx="-20" cy="-26" r="13" fill="#F6C8D8"/><circle cx="18" cy="-34" r="10" fill="#A8D8C8"/><circle cx="8" cy="2" r="12" fill="#F2C879"/><circle cx="-26" cy="6" r="8" fill="#A8C8E8"/>')
        s.append(smooth_line([(-52,28),(52,28)],"#A67C52",9))
    elif kind=="palette":
        s.append(smooth_shape(ellipse_pts(0,0,56,46,rot=-12),"#E8C8A0","#A67C52",5))
        for (x,y,c) in [(-32,-20,"#E88AA0"),(-6,-30,"#F2C879"),(22,-22,"#8AB8D8"),(34,4,"#9AC89A"),(8,24,"#C8A8E8"),(-26,16,"#F6A87A")]:
            s.append(f'<circle cx="{x}" cy="{y}" r="11" fill="{c}"/>')
        s.append('<circle cx="-38" cy="22" r="8" fill="#FFF6EA" stroke="#A67C52" stroke-width="3.5"/>')
    elif kind=="brushbig":
        s.append(smooth_line([(-30,52),(22,-18)],"#C9A87A",13))
        s.append(smooth_shape([(14,-26),(38,-52),(52,-38),(30,-12)],"#E88AA0","#C46A84",4.5))
        s.append(smooth_line([(10,-14),(28,-30)],"#D8D8D8",10))
    elif kind=="coffeebig":
        s.append(smooth_shape([(-40,-28),(40,-28),(32,42),(0,50),(-32,42)],"#FFF6EA","#A67C52",5))
        s.append(smooth_shape(ellipse_pts(0,-28,40,11),"#A67C52","#8A6242",4))
        s.append(smooth_line([(40,-10),(60,2),(40,24)],"#A67C52",8))
        s.append(smooth_line([(-14,-48),(-20,-64)],"#D8C8B8",6));s.append(smooth_line([(12,-48),(6,-64)],"#D8C8B8",6))
        s.append(smooth_shape(heart_pts(0,12,20),"#F6A8BC","#E08AA0",4))
    elif kind=="earphonebig":
        s.append('<circle cx="-26" cy="-34" r="18" fill="#FFFFFF" stroke="#A67C52" stroke-width="5"/><circle cx="30" cy="-44" r="18" fill="#F6C8D8" stroke="#E08AA0" stroke-width="5"/>')
        s.append(smooth_line([(-26,-16),(-36,24),(0,54),(38,24),(30,-26)],"#A67C52",6))
    elif kind=="laptop":
        s.append(smooth_shape([(-52,-44),(52,-44),(52,26),(-52,26)],"#F6B8C8","#E08AA0",5))
        s.append(smooth_shape([(-42,-34),(42,-34),(42,16),(-42,16)],"#FFF6F0","#E8C8D0",4))
        s.append(smooth_shape([(-62,26),(62,26),(54,46),(-54,46)],"#E8A8B8","#C47A8A",5))
        s.append(star_path(0,-10,18,"#F2C879"))
        s.append(smooth_line([(-30,4),(30,4)],"#E8C8D0",5))
    elif kind=="table":
        # 餐桌:桌面椭圆+垂布裙边+两条桌腿横档,桌上餐盘与蜡烛
        s.append(smooth_line([(-44,6),(-50,58)],"#A87A52",11))
        s.append(smooth_line([(44,6),(50,58)],"#A87A52",11))
        s.append(smooth_line([(-48,42),(48,42)],"#C9A87A",7))
        s.append(smooth_shape([(-62,-20),(62,-20),(54,10),(28,4),(0,11),(-28,4),(-54,10)],"#FFF6EA","#D8B8A8",5))
        s.append(smooth_shape(ellipse_pts(0,-22,64,19),"#FFFDF6","#D8B8A8",5))
        s.append(smooth_shape(ellipse_pts(-8,-26,34,12),"#FBDCE6","#E8A8B8",4))
        s.append(smooth_shape(ellipse_pts(-8,-28,21,8),"#FFFFFF","#E8C8D0",3.5))
        s.append(smooth_shape(ellipse_pts(-8,-34,13,9,rot=-14),"#E8A868","#B87A3A",4))
        s.append(smooth_line([(42,-30),(42,-48)],"#FFF6EA",13))
        s.append(smooth_shape(ellipse_pts(42,-56,7,11),"#F2C879","#E0A94E",3.5))
        s.append('<circle cx="-50" cy="-30" r="8" fill="#C45A52"/><circle cx="-50" cy="-30" r="3.5" fill="#F2C879"/>')
    elif kind=="treebig":
        s.append(smooth_shape([(-46,40),(0,-66),(46,40)],"#7A9A6A","#5E7A4E",5))
        s.append(star_path(0,-76,16,"#F2C879"))
        s.append('<circle cx="-16" cy="-8" r="8" fill="#E88A8A"/><circle cx="18" cy="14" r="8" fill="#F6B8C8"/><circle cx="2" cy="-36" r="8" fill="#F2C879"/><circle cx="-24" cy="24" r="7" fill="#8AB8D8"/>')
        s.append(smooth_shape([(-10,40),(10,40),(10,56),(-10,56)],"#A67C52","#8A6242",4))
    elif kind=="stockingbig":
        s.append(smooth_shape([(-24,-56),(24,-56),(24,-6),(52,16),(44,44),(0,36),(-24,8)],"#C45A52","#A84A44",5))
        s.append(smooth_shape([(-27,-62),(27,-62),(27,-42),(-27,-42)],"#FFF6EA","#D8C8B8",4.5))
        s.append(star_path(2,-12,14,"#F2C879"))
        s.append('<circle cx="-8" cy="18" r="5" fill="#FFF6EA"/><circle cx="18" cy="26" r="5" fill="#FFF6EA"/>')
    elif kind=="drumstick":
        # 参考结构:水滴形肉身(宽端圆润、向骨头端明显收窄)+短实骨干+双圆骨节
        # 骨头先画,肉身压住骨干上端,衔接成一整块,不留空心圈/断开感
        s.append(smooth_shape([(2,40),(16,20),(52,42),(40,64)],"#F3E0C2","#B88A5A",5.5))
        s.append('<circle cx="40" cy="60" r="16" fill="#F3E0C2" stroke="#B88A5A" stroke-width="5.5"/>'
                 '<circle cx="58" cy="46" r="16" fill="#F3E0C2" stroke="#B88A5A" stroke-width="5.5"/>'
                 '<circle cx="36" cy="55" r="5" fill="#FFF8EC"/><circle cx="54" cy="41" r="5" fill="#FFF8EC"/>')
        s.append(smooth_shape([(-42,-28),(-34,-58),(-2,-72),(26,-62),(38,-34),(34,-4),(20,26),(4,40),
                               (-16,34),(-38,10),(-46,-10)],"#E8A868","#B87A3A",5.5))
        s.append(smooth_shape(ellipse_pts(-26,-38,23,14,rot=-32),"#F6C88A","#F6C88A",3))
        s.append(smooth_line([(-38,18),(-14,30),(8,28)],"#C98A4E",4.5))
        s.append(smooth_line([(24,-38),(30,-12),(24,12)],"#C98A4E",4.5))
    elif kind=="violin":
        # 参考结构:上琴身较窄/下琴身较宽/中间 C 腰收窄,f 孔夹琴码,
        # 深色指板沿琴颈到琴头卷轴,四根弦从指板过琴码到尾钮,左下腮托
        s.append(smooth_shape([(-9,-66),(9,-66),(11,-38),(-11,-38)],"#8A5A3A","#6A3E1E",4.5))  # 琴颈/弦轴箱
        s.append(smooth_line([(-9,-58),(-22,-62)],"#6A3E1E",7))
        s.append(smooth_line([(9,-50),(22,-54)],"#6A3E1E",7))
        s.append('<circle cx="0" cy="-82" r="16" fill="#A86838" stroke="#6A3E1E" stroke-width="4.5"/>')
        s.append(smooth_line([(-8,-86),(0,-91),(8,-84),(2,-76),(-5,-80)],"#6A3E1E",4))  # 卷轴
        body=[(-18,-40),(18,-40),(37,-27),(39,-8),(31,6),(36,20),(48,36),(45,60),(23,72),
              (-23,72),(-45,60),(-48,36),(-36,20),(-31,6),(-39,-8),(-37,-27)]
        s.append(smooth_shape(body,"#C47A4A","#96582A",5.5))
        inner=[(x*0.86,y*0.88+4) for x,y in body]
        s.append(smooth_shape(inner,"none","#A86838",3).replace('fill="none"','fill="none" fill-opacity="0"'))
        s.append(smooth_shape([(-7,-68),(7,-68),(11,-2),(-11,-2)],"#4A3226","#4A3226",3))  # 指板
        s.append(smooth_shape([(-19,14),(19,14),(15,26),(-15,26)],"#E8C8A0","#B88A5A",3.5))  # 琴码
        s.append(smooth_shape([(-11,36),(11,36),(7,60),(-7,60)],"#4A3226","#4A3226",3))  # 尾钮
        s.append(smooth_line([(-25,0),(-21,14),(-26,30)],"#5A3418",4.5))  # f 孔
        s.append(smooth_line([(25,0),(21,14),(26,30)],"#5A3418",4.5))
        s.append('<circle cx="-25" cy="-1" r="3.8" fill="#5A3418"/><circle cx="25" cy="-1" r="3.8" fill="#5A3418"/>'
                 '<circle cx="-26" cy="31" r="3.8" fill="#5A3418"/><circle cx="26" cy="31" r="3.8" fill="#5A3418"/>')
        for sx in (-7.5,-2.5,2.5,7.5):
            s.append(smooth_line([(sx,-66),(sx*1.15,20),(sx*0.8,48)],"#F6E8D8",2.2))
    elif kind=="record":
        # 黑胶唱片机:方形机身+左转盘黑胶+右唱臂
        s.append(smooth_shape([(-52,-36),(-24,-38),(24,-38),(52,-36),(60,-18),(60,28),(52,46),(24,48),(-24,48),(-52,46),(-60,28),(-60,-18)],"#C9A87A","#A87A52",5.5))
        s.append(smooth_shape([(-46,-28),(-20,-30),(20,-30),(46,-28),(52,-14),(52,24),(46,38),(20,40),(-20,40),(-46,38),(-52,24),(-52,-14)],"#E8D0AC","#C9A87A",3.5))
        s.append('<circle cx="-14" cy="4" r="34" fill="#3A3A3A" stroke="#222222" stroke-width="5"/>')
        s.append('<circle cx="-14" cy="4" r="24" fill="none" stroke="#5A5A5A" stroke-width="3"/>')
        s.append('<circle cx="-14" cy="4" r="13" fill="#E88A8A"/>')
        s.append('<circle cx="-14" cy="4" r="4" fill="#FFF6EA"/>')
        s.append(smooth_line([(44,-20),(16,2)],"#8A8A8A",7))
        s.append('<circle cx="45" cy="-21" r="10" fill="#8A6242" stroke="#6A4A2E" stroke-width="3.5"/>')
        s.append('<circle cx="42" cy="30" r="6" fill="#C45A52"/>')
    elif kind=="pudding":
        s.append(smooth_shape([(-42,34),(-34,-22),(0,-34),(34,-22),(42,34)],"#F8D8A8","#D8A868",5))
        s.append(smooth_shape([(-34,-20),(0,-34),(34,-20),(24,-6),(10,-16),(-4,-6),(-18,-16)],"#C98A5A","#A86A3A",4))
        s.append('<circle cx="0" cy="-38" r="11" fill="#E88A8A" stroke="#C45A5A" stroke-width="4"/>')
        s.append('<circle cx="-15" cy="10" r="5" fill="#8A6242"/><circle cx="15" cy="10" r="5" fill="#8A6242"/>')
        s.append(smooth_line([(-7,22),(0,27),(7,22)],"#8A6242",4.5))
        s.append(smooth_shape(ellipse_pts(0,42,52,10),"#FBDCE6","#E8A8B8",4))
    elif kind=="lollipop":
        s.append('<circle cx="0" cy="-18" r="42" fill="#FBDCE6" stroke="#E08AA0" stroke-width="5"/>')
        s.append(smooth_line([(-28,-38),(28,2)],"#F6B8C8",13))
        s.append(smooth_line([(-36,-14),(36,-22)],"#FFFFFF",11))
        s.append(smooth_line([(0,24),(0,58)],"#E8D8C8",9))
        s.append(smooth_shape([(-4,26),(-26,14),(-28,34),(-6,38)],"#E88AA0","#C46A82",4))
        s.append(smooth_shape([(4,26),(26,14),(28,34),(6,38)],"#E88AA0","#C46A82",4))
    elif kind=="apple":
        s.append(smooth_shape([(-34,-18),(-14,-34),(0,-24),(14,-34),(34,-18),(40,14),(20,44),(0,50),(-20,44),(-40,14)],"#E88A8A","#C45A5A",5))
        s.append(smooth_line([(0,-26),(4,-44)],"#8A6242",7))
        s.append(smooth_shape(ellipse_pts(20,-42,18,10,rot=-24),"#8AB884","#5E8A5A",4))
        s.append('<circle cx="-14" cy="-2" r="5" fill="#8A4A4A"/><circle cx="14" cy="-2" r="5" fill="#8A4A4A"/>')
        s.append(smooth_line([(-8,12),(0,18),(8,12)],"#8A4A4A",4.5))
        s.append('<circle cx="-26" cy="10" r="8" fill="#F6B8C8" opacity="0.7"/><circle cx="26" cy="10" r="8" fill="#F6B8C8" opacity="0.7"/>')
    elif kind=="coffee":
        s.append(smooth_shape([(-40,-16),(40,-16),(34,38),(0,46),(-34,38)],"#FFF6EA","#C9A87A",5))
        s.append(smooth_shape(ellipse_pts(0,-16,40,11),"#C9A87A","#A87A52",4))
        s.append(smooth_shape(ellipse_pts(0,-16,28,7),"#8A6242","#8A6242",3))
        s.append(smooth_line([(40,-4),(58,4),(40,22)],"#C9A87A",8))
        for dx in (-18,0,18):
            s.append(smooth_line([(dx,-34),(dx-8,-52),(dx,-70)],"#D8C8B8",6))
        s.append(smooth_shape(heart_pts(0,14,15),"#E8A8A8","#C47A7A",3.5))
    elif kind=="sleigh":
        s.append(smooth_shape([(-58,-6),(30,-6),(52,-34),(62,-30),(44,10),(-40,16),(-58,6)],"#C45A52","#A84A44",5))
        s.append(smooth_shape(ellipse_pts(-20,-22,30,20),"#8AB884","#5E8A5A",5))
        s.append(star_path(18,-30,20,"#F2C879"))
        s.append(smooth_line([(-62,34),(58,34)],"#A67C52",7))
        s.append(smooth_line([(-40,16),(-40,34)],"#A67C52",6))
        s.append(smooth_line([(34,12),(34,34)],"#A67C52",6))
        s.append(smooth_line([(58,34),(70,22)],"#A67C52",7))
    return "".join(s)

def unit_foreground(brief, pal, seed):
    """大单元重复:720×1280 单元内错落排布,整图 2×2 重复,边缘环绕衔接。"""
    rng = random.Random(seed)
    if brief.get("animal") == "bear" and "草莓" not in brief.get("theme",""):
        cats = []
        for (x, y, sc, rot, shape, fill, stroke, ow, ear_in, face, acc, scarf_c) in UNIT_BEARS:
            spec = {"shape": shape, "fill": fill, "stroke": stroke, "outline_w": ow,
                    "ear_in": ear_in, "face": face, "accessory": acc, "scarf_c": scarf_c}
            cats.append({"spec": spec, "x": x, "y": y, "scale": sc * 0.84, "rot": rot,
                         "radius": 125 * sc * 0.84})
        return _unit_render(brief, pal, rng, cats, bear_head_v4)
    if brief.get("animal") == "dog" and "哈巴" not in brief.get("theme",""):
        cats = []
        for (x, y, sc, rot, shape, fill, stroke, ow, ear, el, face, acc, spot, scarf_c) in UNIT_DOGS:
            spec = {"shape": shape, "fill": fill, "stroke": stroke, "outline_w": ow,
                    "ear": ear, "ear_len": el, "face": face, "accessory": acc, "spot": spot, "scarf_c": scarf_c}
            _ms = spec.get("motif_scale")
        cats.append({"spec": spec, "x": x, "y": y, "scale": _ms if _ms else sc * 0.84, "rot": rot,
                     "radius": 118 * _ms if _ms else 125 * sc * 0.84})
        return _unit_render(brief, pal, rng, cats, dog_head_v4)
    cats = []
    for idx_c, (x, y, sc, rot, shape, fill, stroke, ow, ww, wc, face, acc, cal) in enumerate(UNIT_CATS):
        spec = {"shape": shape, "fill": fill, "stroke": stroke, "outline_w": ow,
                "whisker_w": ww, "whisker_c": wc, "face": face, "accessory": acc,
                "calico": cal and brief.get("calico", True)}
        theme_kw = brief.get("theme", "")
        if "三花" in theme_kw and idx_c in (2, 8, 11):
            spec["calico"] = True
        if "狸花" in theme_kw and idx_c in (0, 4, 6, 10):
            spec["tabby"] = True
            spec["fill"] = ["#E8E0D2", "#D8CFC0", "#EDE6DA", "#E2D8C8"][idx_c % 4]
        if not brief.get("calico"):
            spec["accessory"] = {"santa": "party", "holly": "flower"}.get(acc, acc)
        if "草莓" in theme_kw:
            spec["motif"]=["bearx0","strawhalf","bearx1","candybig","bearx2","bearx3","strawhalf","bearx4","candybig","bearx0","bearx1","strawhalf"][idx_c]
        if "雪纳瑞" in theme_kw:
            spec["motif"]=["schn0","schn1","treebig","schn2","schn3","schn4","treebig","schn0","schn1","schn2","schn3","schn4"][idx_c]
        if "小猪" in theme_kw:
            spec["motif"]=["pig0","ginger","pig1","pig2","treebig","pig3","pig4","pig0","pig1","ginger","pig2","pig3"][idx_c]
        if "画画" in theme_kw:
            spec["motif"]=[None,None,"easel",None,None,"palette",None,None,"brushbig",None,None,"easel"][idx_c]
            spec["accessory"]="beret"
        if "哈巴" in theme_kw:
            spec["motif"]=["pug0","dal0","laptop","pug1","dal1","coffeebig","pug2","dal2","earphonebig","pug3","dal3","treebig"][idx_c]
            spec["face"]=["happy","o","sleepy","tongue"][idx_c%4]
        if "晚餐" in theme_kw:
            spec["shape"]=["longhair","persian","garfield","fox","longhair","persian","garfield","fox","longhair","persian","garfield","fox"][idx_c]
            spec["accessory"]=["chefhat","treehat2","stockinghat","chefhat","treehat2","stockinghat","chefhat","treehat2","stockinghat","chefhat","treehat2","stockinghat"][idx_c]
            spec["motif"]=["drumstick","violin","record","table","treebig","stockingbig","drumstick","violin","record","table","treebig","stockingbig"][idx_c]
            # 物件批大小匀称:按各元素天然尺寸校准,不套猫头大小差
            spec["motif_scale"]={"drumstick":1.04,"violin":0.94,"record":1.10,"table":1.04,"treebig":1.08,"stockingbig":1.14}[spec["motif"]] * [1.0,0.97,1.03,0.98,1.02,0.96][idx_c%6]
            fills=[("#FFF6EA","#C45A52"),("#F6E8D8","#7A9A6A"),("#F8D8B8","#B87A4A"),("#F6A87A","#B86A3A"),
                   ("#FDF0E4","#C48AA0"),("#E8F0E0","#7A9A6A"),("#F2C8A0","#A86838"),("#F8C8A0","#B87A4A"),
                   ("#FFF0F4","#C45A52"),("#F6EDE0","#8A7A5A"),("#F6B88A","#B86A3A"),("#F2A070","#A85A3A")]
            spec["fill"],spec["stroke"]=fills[idx_c]
            spec["marking"]=[[(-44,-32,24,20,"#C45A52",-12)],[(44,-32,24,20,"#7A9A6A",12)],[(0,-48,30,16,"#E0A94E",0)],
                             [(-34,26,34,24,"#FFF6EA",0)],[(-44,-32,24,20,"#E88AA0",-12)],[(44,-32,24,20,"#8AB884",12)],
                             [(0,-48,30,16,"#B86A3A",0)],[(-34,26,34,24,"#FFFFFF",0)],[(-44,-32,24,20,"#C45A52",-12)],
                             [(44,-32,24,20,"#C9A87A",12)],[(0,-48,30,16,"#A85A3A",0)],[(-34,26,34,24,"#FFF6EA",0)]][idx_c]
            spec["face"]=["happy","o","sleepy","tongue","happy","o","sleepy","happy","tongue","o","sleepy","happy"][idx_c]
            spec["whisker_light"]=["#E8B8B0","#B8D0B0","#E0C0A0","#F0D0B0","#E8C8D8","#C8D8B8"][idx_c%6]
        if "布偶" in theme_kw:
            spec["shape"]=["longhair","persian","garfield","longhair","persian","garfield","longhair","persian","garfield","longhair","persian","garfield"][idx_c]
            spec["accessory"]=["musicbow","puddinghat","lollihat","musicbow","puddinghat","lollihat","musicbow","puddinghat","lollihat","musicbow","puddinghat","lollihat"][idx_c]
            spec["motif"]=[None,"pudding",None,"lollipop",None,None,None,"pudding",None,"lollipop",None,None][idx_c]
            if idx_c%2==0:  # 布偶:奶油脸深耳蓝眼感
                fills=[("#FFF6EA","#C9A87A"),("#FDF0E4","#B89878"),("#FFF0F4","#C48AA0"),("#F6EDE0","#A88A6A"),("#FFF6EA","#C9A87A"),("#FDF0E4","#B89878")]
                spec["fill"],spec["stroke"]=fills[(idx_c//2)%6]
                spec["marking"]=[[(-46,-30,26,22,"#8A7A6A",-12),(46,-30,26,22,"#8A7A6A",12)],[(-46,-30,26,22,"#A89888",-12),(46,-30,26,22,"#A89888",12)],[(-46,-30,26,22,"#C48AA0",-12),(46,-30,26,22,"#C48AA0",12)]][(idx_c//2)%3]
            else:  # 黑白狸花
                spec["fill"],spec["stroke"]="#FFFFFF","#6A6A6A"
                spec["marking"]=[[(-40,-36,34,26,"#3A3A3A",-10),(30,30,26,20,"#3A3A3A",10)],
                                 [(40,-36,34,26,"#3A3A3A",10),(-30,30,26,20,"#3A3A3A",-10)],
                                 [(0,-48,36,20,"#3A3A3A",0),(-44,10,22,28,"#3A3A3A",8)],
                                 [(-40,-36,34,26,"#5A5A5A",-10),(44,6,22,28,"#5A5A5A",-8)],
                                 [(40,-36,34,26,"#3A3A3A",10),(-44,10,22,28,"#3A3A3A",8)],
                                 [(0,-48,36,20,"#5A5A5A",0),(30,30,26,20,"#5A5A5A",10)]][(idx_c//2)%6]
            spec["face"]=["happy","o","sleepy","tongue","happy","o","sleepy","happy","tongue","o","sleepy","happy"][idx_c]
            spec["whisker_light"]=["#D8A8B8","#C9C9C9","#E0B8A8","#B8C8D8","#D8C8A8","#C8B8D8"][idx_c%6]
        if "狐狸" in theme_kw:
            spec["shape"]=["fox","fox2","fox","fox2","fox","fox2","fox","fox2","fox","fox2","fox","fox2"][idx_c]
            spec["accessory"]=["applehat","cuphat","starhat","earmuff","applehat","cuphat","starhat","earmuff","applehat","cuphat","starhat","earmuff"][idx_c]
            spec["motif"]=[None,"apple",None,"coffee",None,None,None,"apple",None,"coffee",None,None][idx_c]
            fills=[("#F6A87A","#B86A3A"),("#FBE8D8","#C9A87A"),("#F6C8C8","#C48A8A"),("#E8D8C8","#A88A6A"),
                   ("#F2A070","#A85A3A"),("#D8E4D8","#8AA88A"),("#F8D8A8","#C49A5A"),("#E8D0E8","#A88AB8"),
                   ("#F6B8A0","#C47A5A"),("#FFF0E0","#C9B090"),("#E8A878","#A86838"),("#FBD8E0","#C48AA0")]
            spec["fill"],spec["stroke"]=fills[idx_c]
            # 白下巴+耳斑色块
            _mk=[[(-34,26,34,24,"#FFF6EA",0),(-44,-34,22,18,"#8A5A3A",-12)],
                 [(-34,26,34,24,"#FFFFFF",0),(44,-34,22,18,"#C9A87A",12)],
                 [(-34,26,34,24,"#FFF0F4",0),(0,-46,30,16,"#E88AA0",0)],
                 [(-34,26,34,24,"#FFF6EA",0),(-44,-34,22,18,"#6A7A6A",-12),(44,-34,22,18,"#6A7A6A",12)],
                 [(-34,26,34,24,"#FFFFFF",0),(0,-46,26,15,"#B86A3A",0)],
                 [(-34,26,34,24,"#F0F8F0",0),(-46,4,20,26,"#8AB884",8)],
                 [(-34,26,34,24,"#FFF6EA",0),(46,4,20,26,"#E0A94E",-8)],
                 [(-34,26,34,24,"#FAF0FA",0),(0,-46,28,16,"#B898C8",0)],
                 [(-34,26,34,24,"#FFFFFF",0),(-44,-34,22,18,"#A85A3A",-12)],
                 [(-34,26,34,24,"#FFF6EA",0),(44,-34,22,18,"#C9B090",12)],
                 [(-34,26,34,24,"#FFF0E0",0),(0,-46,30,16,"#8A5A3A",0)],
                 [(-34,26,34,24,"#FFF0F4",0),(-46,4,20,26,"#E8A8B8",8)]]
            spec["marking"]=_mk[idx_c]
            spec["face"]=["happy","o","sleepy","tongue","happy","o","sleepy","happy","tongue","o","sleepy","happy"][idx_c]
            spec["whisker_light"]=["#E8C8A8","#D8B898","#F0D0B0","#E0BFA0"][idx_c%4]
        if "长毛" in theme_kw:
            spec["shape"]=["longhair","garfield","persian","longhair","persian","garfield",
                           "longhair","persian","garfield","longhair","persian","garfield"][idx_c]
            spec["accessory"]=["antlers","santa","holly","bow","star","antlers",
                               "santa","holly","bow","star","antlers","santa"][idx_c]
            spec["motif"]=[None,"star",None,"snow",None,"bell",None,None,None,None,None,None][idx_c]
            fills=[("#FFF6EA","#B85A6A"),("#F6C89A","#B07A4A"),("#F2EDE6","#8A7A8E"),
                   ("#FDECEF","#C45A52"),("#EDE6DA","#7A8A7A"),("#F2B880","#A8683A"),
                   ("#FFF6EA","#5E8A5A"),("#F2EDE6","#8E7A6A"),("#F6C89A","#B07A4A"),
                   ("#FDECEF","#B85A6A"),("#EDE6DA","#7A8A7A"),("#F2B880","#A8683A")]
            spec["fill"],spec["stroke"]=fills[idx_c]
            marks=[[(-44,-30,28,20,"#E8A85C",-14),(48,20,18,14,"#C45A52",10)],
                   [(42,-32,27,20,"#D98A4E",12),(-50,20,18,14,"#FFF6EA",-8)],
                   [(-18,-38,26,17,"#C8B8C8",-6),(52,18,18,14,"#E8C8D8",10)],
                   [(44,-30,28,20,"#F2A9B8",14),(-52,20,18,14,"#8AB884",-8)],
                   [(-44,-28,27,20,"#B8A8B8",-12),(50,22,18,14,"#F2C8D8",8)],
                   [(16,-40,25,16,"#D98A4E",6),(-54,18,17,13,"#FFF6EA",-8)],
                   [(-42,-32,28,20,"#8AB884",-12),(52,18,18,14,"#E8A85C",10)],
                   [(44,-28,27,20,"#C8B8A8",12),(-50,22,18,14,"#F2A9B8",-8)],
                   [(-18,-36,26,17,"#D98A4E",-6),(52,20,18,14,"#FFF6EA",10)],
                   [(42,-32,28,20,"#F2A9B8",12),(-52,18,18,14,"#8AB884",-10)],
                   [(-44,-28,27,20,"#B8C8B8",-12),(50,20,18,14,"#E8C8D8",8)],
                   [(14,-40,25,16,"#D98A4E",4),(-54,18,17,13,"#FFF6EA",-8)]]
            spec["marking"]=marks[idx_c]
            spec["whisker_light"]=["#D8A8B8","#C9A87A","#A8B8C8","#E0B8A8","#B8C8B0","#D8B878","#A8C8B8","#C8B8D8","#E0C0A0","#D8A8C0","#B0C0B8","#E8C898"][idx_c]
        if "头饰" in theme_kw:
            spec["accessory"] = ["santa", "antlers", "treehat", "elf", "holly", "bow",
                                 "star", "snowman", "santa", "antlers", "bow", "treehat"][idx_c]
            spec["shape"] = ["bean", "puffcheek", "longface", "flop", "tuft", "heartface",
                             "squircle", "dumpling", "pear", "widecheek", "chin", "cloudface"][idx_c]
            spec["motif"] = [None, "star", None, "snow", None, "bell",
                             None, "sleigh", None, "star", None, "bell"][idx_c]
            # 圣诞配色:奶油白/粉猫脸 + 红绿描边
            fills=[("#FFF6EA","#C45A52"),("#FDECEF","#B85A6A"),("#FFF6EA","#5E8A5A"),
                   ("#FDF0DC","#A67C52"),("#FFF6EA","#5E8A5A"),("#FDECEF","#C45A52"),
                   ("#FFF6EA","#8A6A3A"),("#FDF0DC","#C45A52"),("#FFF6EA","#C45A52"),
                   ("#FDECEF","#B85A6A"),("#FFF6EA","#5E8A5A"),("#FDF0DC","#A67C52")]
            spec["fill"], spec["stroke"] = fills[idx_c]
            marks=[
             [(-44,-30,30,22,"#E8A85C",-16),(48,20,20,16,"#C45A52",10)],
             [(44,-32,28,21,"#9A6A4E",14),(-52,22,18,14,"#E8A85C",-8)],
             [(-16,-38,28,18,"#8AB884",-6),(54,16,19,15,"#E8A85C",10)],
             [(40,-30,27,20,"#E8A85C",12),(-54,18,18,14,"#9A6A4E",-10)],
             [(-46,-28,29,21,"#C45A52",-14),(50,24,18,14,"#8AB884",8)],
             [(18,-40,26,17,"#9A6A4E",6),(-56,20,17,13,"#E8A85C",-8)],
             [(-42,-32,28,20,"#8AB884",-12),(52,18,19,15,"#C45A52",10)],
             [(46,-28,27,20,"#E8A85C",14),(-50,24,18,14,"#8AB884",-8)],
             [(-20,-36,27,18,"#E8A85C",-6),(54,20,18,14,"#9A6A4E",10)],
             [(42,-34,28,21,"#C45A52",12),(-54,16,17,13,"#E8A85C",-10)],
             [(-48,-26,29,21,"#9A6A4E",-16),(48,22,19,15,"#8AB884",8)],
             [(14,-42,25,16,"#8AB884",4),(-56,18,18,14,"#C45A52",-8)],
            ]
            spec["marking"]=marks[idx_c]
        if "围巾" in theme_kw and idx_c in (1, 5, 9):
            spec["accessory"] = "scarf"
            spec["scarf_c"] = "#A67C52" if "咖" in theme_kw else "#D98A7C"
        _ms = spec.get("motif_scale")
        cats.append({"spec": spec, "x": x, "y": y, "scale": _ms if _ms else sc * 0.84, "rot": rot,
                     "radius": 118 * _ms if _ms else 125 * sc * 0.84})
    return _unit_render(brief, pal, rng, cats, cat_head_v4)


def _unit_render(brief, pal, rng, cats, head_fn):
    names = list(brief["fillers"])
    head=[n for n in names if "heart" in n or n in ("meteor","snowflake","musicnote","pawprint")]
    rest=[n for n in names if n not in head]; rng.shuffle(rest); names=head+rest
    fillers, fi, tries = [], 0, 0
    while len(fillers) < 10 and tries < 9000:
        tries += 1
        fx = rng.uniform(0, UNIT_W); fy = rng.uniform(0, UNIT_H)
        if any(min(abs(fx - c["x"]), UNIT_W - abs(fx - c["x"])) ** 2 +
               min(abs(fy - c["y"]), UNIT_H - abs(fy - c["y"])) ** 2 < (c["radius"] + 52) ** 2
               for c in cats):
            continue
        if any(min(abs(fx - f["x"]), UNIT_W - abs(fx - f["x"])) ** 2 + min(abs(fy - f["y"]), UNIT_H - abs(fy - f["y"])) ** 2 < 150 ** 2 for f in fillers):
            continue
        fillers.append({"name": names[fi % len(names)], "x": fx, "y": fy,
                        "scale": rng.uniform(0.8, 1.2), "rot": rng.uniform(-20, 20)})
        fi += 1
    small = ["star", "star", "dots", "sparkle", "star"]
    added, tries = 0, 0
    while added < 4 and tries < 9000:
        tries += 1
        fx = rng.uniform(0, UNIT_W); fy = rng.uniform(0, UNIT_H)
        if any(min(abs(fx - c["x"]), UNIT_W - abs(fx - c["x"])) ** 2 +
               min(abs(fy - c["y"]), UNIT_H - abs(fy - c["y"])) ** 2 < (c["radius"] + 34) ** 2
               for c in cats):
            continue
        if any(min(abs(fx - f["x"]), UNIT_W - abs(fx - f["x"])) ** 2 + min(abs(fy - f["y"]), UNIT_H - abs(fy - f["y"])) ** 2 < 110 ** 2 for f in fillers):
            continue
        fillers.append({"name": small[added % len(small)], "x": fx, "y": fy,
                        "scale": rng.uniform(0.55, 0.9), "rot": rng.uniform(-20, 20)})
        added += 1
    # 单元内容(每只猫独立绘制一次,重复时复用同一图形=参考图的重复方式)
    unit_parts = []
    for f in fillers:
        unit_parts.append(f'<g transform="translate({f["x"]:.0f} {f["y"]:.0f}) rotate({f["rot"]:.0f}) '
                          f'scale({f["scale"]:.2f})">{filler_v3(f["name"], pal, rng)}</g>')
    for c in cats:
        unit_parts.append(f'<g transform="translate({c["x"]} {c["y"]}) rotate({c["rot"] + rng.uniform(-24, 24):.0f}) '
                          f'scale({c["scale"]})" data-rot="{c["rot"] + rng.uniform(-22,22):.0f}">{motif_big(c["spec"]["motif"], pal) if c["spec"].get("motif") else head_fn(c["spec"], pal, rng)}</g>')
    unit = "".join(unit_parts)
    # 2×2 重复 + 环绕衔接(±单元平移),裁剪到画布
    tiles = []
    for tx in (-UNIT_W, 0, UNIT_W, 2 * UNIT_W):
        for ty in (-UNIT_H, 0, UNIT_H, 2 * UNIT_H):
            tiles.append(f'<use href="#unit" transform="translate({tx} {ty})"/>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
           f'<defs><clipPath id="canvas"><rect width="{W}" height="{H}"/></clipPath>'
           f'<filter id="soften"><feColorMatrix type="saturate" values="0.78"/></filter>'
           f'<g id="unit">{unit}</g></defs>'
           f'<g id="layer-top-foreground-transparent" clip-path="url(#canvas)" filter="url(#soften)">{"".join(tiles)}</g></svg>')
    mains = [{"x": c["x"], "y": c["y"], "radius": c["radius"], "spec": c["spec"], "scale": c["scale"]}
             for c in cats]
    return svg, mains, fillers



# ---------------- 小狗头(形状各异) ----------------
def dog_head_v4(spec, pal, rng):
    fill, line = spec["fill"], spec["stroke"]
    pts = HEAD_SHAPES_NEW.get(spec.get("shape")) or HEAD_SHAPES.get(spec.get("shape","wide"), HEAD_SHAPES["wide"])
    ow = spec.get("outline_w", 6.4)
    ear = spec.get("ear", "#A67C52")
    s = []
    # 垂耳:长短/角度每只不同
    el = spec.get("ear_len", 46)
    s.append(smooth_shape(ellipse_pts(-66, 2, 22, el, rot=14), ear, ear, 4))
    s.append(smooth_shape(ellipse_pts(66, 2, 22, el, rot=-14), ear, ear, 4))
    s.append(smooth_shape(pts, fill, line, ow))
    if spec.get("spot"):
        s.append(_patches(pts, [(42, -20, 30, 26, ear, 12), (-52, 28, 20, 16, ear, -8)], rng))
        s.append(smooth_shape(pts, "none", line, ow).replace('fill="none"', 'fill="none" fill-opacity="0"'))
    # 口鼻
    s.append(smooth_shape(ellipse_pts(0, 30, 30, 21), "#FFF8EE", "#E8D8C4", 3.5))
    s.append(smooth_shape(ellipse_pts(0, 19, 11, 8), "#5A4632", "#5A4632", 3))
    face = spec.get("face", "happy")
    if face == "sleepy":
        s.append(smooth_line([(-36, -2), (-26, 5), (-16, -2)], line, 5))
        s.append(smooth_line([(16, -2), (26, 5), (36, -2)], line, 5))
    elif face == "glasses":
        for cx in (-26, 26):
            s.append(smooth_shape(ellipse_pts(cx, 0, 17, 17), "none", "#EFA9C0", 5).replace(
                'fill="none"', 'fill="none" fill-opacity="0"'))
            s.append(f'<circle cx="{cx}" cy="0" r="4.6" fill="{line}"/>')
        s.append(smooth_line([(-9, -2), (0, -6), (9, -2)], "#EFA9C0", 4.5))
    else:
        s.append(f'<circle cx="-25" cy="0" r="4.8" fill="{line}"/><circle cx="25" cy="0" r="4.8" fill="{line}"/>')
    if face == "tongue":
        s.append(smooth_shape([(-9, 34), (0, 40), (9, 34), (7, 52), (0, 56), (-7, 52)],
                              "#F6B8C4", "#D98CA6", 3.8))
    else:
        s.append(smooth_line([(0, 27), (-2, 34), (-9, 37)], line, 4.2))
        s.append(smooth_line([(0, 27), (2, 34), (9, 37)], line, 4.2))
    s.append(f'<circle cx="-46" cy="24" r="8.5" fill="#F2A9B8" opacity="0.55"/>'
             f'<circle cx="46" cy="24" r="8.5" fill="#F2A9B8" opacity="0.55"/>')
    acc = spec.get("accessory", "none")
    if acc == "scarf":
        band = [(-56, 44), (-20, 56), (28, 56), (58, 42), (54, 64), (18, 76), (-26, 76), (-52, 64)]
        sc = spec.get("scarf_c", "#D98A7C")
        s.append(smooth_shape(band, sc, sc, 5))
        s.append(smooth_shape([(32, 58), (54, 52), (62, 96), (40, 102)], sc, sc, 5))
    elif acc == "santa":
        s.append(f'<g transform="translate(8 -26) scale(0.8)">{accessory_svg("santa", pal, rng)}</g>')
    elif acc == "bow":
        s.append(accessory_svg("bow", pal, rng))
    elif acc == "star":
        s.append(star_path(38, -44, 17, "#E3B34E", rot=10))
    elif acc == "holly":
        s.append(smooth_shape(ellipse_pts(-52, -44, 20, 11, rot=-30), "#5E8A5A", "#4E7D4A", 4))
        s.append(smooth_shape(ellipse_pts(-24, -50, 20, 11, rot=24), "#7FA876", "#4E7D4A", 4))
        s.append(f'<circle cx="-38" cy="-34" r="8" fill="#C45A52"/><circle cx="-26" cy="-28" r="7" fill="#C45A52"/>')
    return "".join(s)


UNIT_DOGS = [
    # x,y,scale,rot,shape,fill,stroke,outline_w,ear,ear_len,face,accessory,spot,scarf_c
    (150, 150, 1.28, -4, "round", "#FFF6E8", "#C49A72", 6.2, "#C49A72", 52, "happy", "scarf", True, "#D98A7C"),
    (445, 125, 1.12, 3, "fluffy", "#F6E3D8", "#B98A6E", 5.6, "#D9B89A", 40, "tongue", "bow", False, "#A8BC96"),
    (655, 255, 1.22, 7, "flat", "#EEF0EA", "#A8B4C4", 5.2, "#C9CFE0", 38, "sleepy", "none", True, "#E3B34E"),
    (95, 445, 0.98, -21, "long", "#F7E8C8", "#C4A06E", 5.0, "#D9BE96", 36, "sleepy", "star", False, "#E8A9B8"),
    (345, 415, 1.32, -2, "fluffy", "#E4EAD8", "#8A7A5E", 6.6, "#A67C52", 54, "happy", "scarf", False, "#A8C4D4"),
    (595, 545, 1.14, -5, "round", "#FFFBF2", "#C4BCAE", 5.0, "#E3D2B8", 44, "glasses", "none", True, "#D98A7C"),
    (185, 715, 1.5, 4, "round", "#F6DCE2", "#B98A7C", 7.0, "#C49A72", 56, "tongue", "star", False, "#E3B34E"),
    (515, 775, 1.18, -9, "pointy", "#FFF3DC", "#C49A72", 5.2, "#E8B88A", 30, "happy", "holly", True, "#A8BC96"),
    (125, 995, 1.24, 8, "long", "#EEF2E8", "#8AA87C", 5.8, "#A8C49A", 48, "happy", "scarf", False, "#E8C87C"),
    (435, 1035, 1.3, -3, "fluffy", "#F6E3D8", "#B98A6E", 5.8, "#8A6A52", 46, "o", "bow", True, "#D98A7C"),
    (660, 1145, 1.05, 15, "pointy", "#E8F0E4", "#8AA87C", 5.8, "#A8C49A", 28, "sleepy", "none", False, "#A8C4D4"),
    (260, 1225, 1.2, -7, "flat", "#FFF6E8", "#C48A7C", 5.4, "#D9A08A", 44, "happy", "scarf", True, "#C45A52"),
]



# ---------------- 主题背景:每套按主题重画,无纯白 ----------------
def theme_background(idx, brief, pal, seed):
    """3 张背景按主题重画,但只有模糊笔触与色彩晕染,禁止清晰图案/元素/底纹,无纯白。
    1=柔和大晕染;2=暖调深晕染;3=斜向笔触晕染。主题只决定色系。"""
    rng = random.Random(seed * 31 + idx * 101 + abs(hash(brief.get("theme", ""))) % 997)
    theme = brief.get("theme", "")
    if "新年" in theme or "春节" in theme:
        bases = ["#F3DEC6", "#F3DCCB", "#F5E2C8"]
        cols_list = [["#F2C8B0", "#FBE3B8", "#F2D8DC", "#E8D0B8"],
                     ["#C48A6E", "#E8A9B8", "#A8BC96", "#E8B88A"],
                     ["#F6D8B8", "#F2C8C0", "#EDE0C0", "#E8C8A8"]]
    elif "圣诞" in theme:
        bases = ["#F3DEC6", "#F3DCCB", "#D8E4D0"]
        cols_list = [["#F2C8C0", "#DCE8D2", "#F9E3C8", "#E8D8E8"],
                     ["#C48A6E", "#8AA87C", "#E8A9B8", "#D98A7C"],
                     ["#D8E6D0", "#F2D8D0", "#EDE3C8", "#C8DCC0"]]
    elif "冬" in theme or "雪" in theme:
        bases = ["#DCE6E2", "#F1E2D2", "#D0DEEA"]
        cols_list = [["#C8DCEA", "#F2D8C8", "#DCE8D2", "#E8DCE8"],
                     ["#C49A72", "#8AA87C", "#A8C4D4", "#E8A9B8"],
                     ["#D0E0EE", "#F2E3D2", "#E0EBE2", "#C8D8E8"]]
    elif "生日" in theme:
        bases = ["#FBE8EC", "#FDE8D8", "#F2EAF8"]
        cols_list = [["#F6C8D8", "#FDE8B8", "#D8E8F6", "#E4D8F6"],
                     ["#F2A9C0", "#F2C49B", "#B8D4F0", "#D8B8E8"],
                     ["#FBE0EA", "#FDEBC8", "#E4DCF6", "#F6D8E0"]]
    elif "春" in theme or "花" in theme:
        bases = ["#FDF0E0", "#FBE8EC", "#EAF2E2"]
        cols_list = [["#F6C8D8", "#DCE8C8", "#FBE3B8", "#E8D8F0"],
                     ["#F2A9C0", "#A8C686", "#F2C49B", "#D8B8E8"],
                     ["#FBE0EA", "#E2EFD2", "#FDEBC8", "#E8E0D0"]]
    else:
        bases = ["#F7ECD8", "#F3E0CC", "#EFE6D2"]
        cols_list = [pal["blobs"], pal["warm_blobs"], pal["blobs"]]
    base, cols = bases[idx % 3], cols_list[idx % 3]
    parts = [f'<rect width="{W}" height="{H}" fill="{base}"/>']
    grads, shapes = "", ""
    n = 8
    for i in range(n):
        c = cols[i % len(cols)]
        cx, cy = rng.uniform(-150, W + 150), rng.uniform(-150, H + 150)
        if idx == 2:  # 斜向笔触:拉长椭圆
            rx, ry, rot = rng.uniform(520, 820), rng.uniform(180, 300), rng.uniform(-38, -18)
        else:
            rx = ry = rng.uniform(460, 820); rot = 0
        strength = 0.85 if idx == 0 else 0.95
        grads += (f'<radialGradient id="tg{idx}_{i}"><stop offset="0%" stop-color="{c}" stop-opacity="{strength}"/>'
                  f'<stop offset="65%" stop-color="{c}" stop-opacity="{strength*0.42:.2f}"/>'
                  f'<stop offset="100%" stop-color="{c}" stop-opacity="0"/></radialGradient>')
        shapes += (f'<ellipse cx="{cx:.0f}" cy="{cy:.0f}" rx="{rx:.0f}" ry="{ry:.0f}" '
                   f'transform="rotate({rot:.0f} {cx:.0f} {cy:.0f})" fill="url(#tg{idx}_{i})"/>')
    # 模糊笔触层:半透明长椭圆+高斯模糊
    strokes = ""
    for i in range(10):
        c = cols[i % len(cols)]
        cx, cy = rng.uniform(0, W), rng.uniform(0, H)
        rx, ry, rot = rng.uniform(300, 560), rng.uniform(70, 140), rng.uniform(-45, 45)
        strokes += (f'<ellipse cx="{cx:.0f}" cy="{cy:.0f}" rx="{rx:.0f}" ry="{ry:.0f}" '
                    f'transform="rotate({rot:.0f} {cx:.0f} {cy:.0f})" fill="{c}" opacity="0.16"/>')
    parts.append(f'<defs>{grads}<filter id="bgblur" x="-40%" y="-40%" width="180%" height="180%">'
                 f'<feGaussianBlur stdDeviation="120"/></filter>'
                 f'<filter id="bgsoft"><feColorMatrix type="saturate" values="0.8"/></filter></defs>')
    parts.append(f'<g filter="url(#bgblur)">{shapes}{strokes}</g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
            f'<g id="layer-bottom-background-theme-{idx+1}" filter="url(#bgsoft)">{"".join(parts)}</g></svg>')


# ---------------- 渲染 / 质检 / 总览 ----------------
def render_png(svg_path, png_path):
    try:
        import cairosvg
        cairosvg.svg2png(url=svg_path, write_to=png_path, output_width=W, output_height=H)
        return
    except ImportError:
        pass
    r = subprocess.run(["resvg", "-w", str(W), "-h", str(H), svg_path, png_path],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("缺少渲染器: pip install cairosvg,或安装 resvg 二进制。" + r.stderr)


def qc(fg_png, mains, fillers):
    from PIL import Image
    import numpy as np
    im = Image.open(fg_png)
    alpha = np.asarray(im.convert("RGBA"))[:, :, 3] > 10
    cells = alpha.reshape(8, H // 8, 4, W // 4).mean(axis=(1, 3))
    overlaps = 0
    for i, a in enumerate(mains):
        for b in mains[i + 1:]:
            if (a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2 < (a["radius"] + b["radius"] - 60) ** 2:
                overlaps += 1
    widths = STROKE_WIDTHS or [0]
    return {"canvas": list(im.size), "coverage": round(float(alpha.mean()), 3),
            "min_cell_coverage": round(float(cells.min()), 3),
            "main_count": len(mains), "filler_count": len(fillers), "overlap_pairs": overlaps,
            "stroke_width_min": min(widths), "stroke_width_max": max(widths),
            "pass": bool(im.size == (W, H) and 0.16 <= alpha.mean() <= 0.5
                         and cells.min() > 0.02 and overlaps == 0 and max(widths) > min(widths) * 1.8)}


def contact_sheet(pngs, out_path):
    from PIL import Image, ImageDraw, ImageFont
    thumbs = []
    for p in pngs:
        im = Image.open(p).convert("RGB"); im.thumbnail((380, 676))
        thumbs.append((os.path.basename(p), im))
    sheet = Image.new("RGB", (len(thumbs) * 400 + 20, 740), "#F2EFE9")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 19)
    except Exception:
        font = ImageFont.load_default()
    for i, (name, im) in enumerate(thumbs):
        x = 20 + i * 400
        sheet.paste(im, (x, 16))
        draw.text((x, 16 + im.height + 8), name[:36], fill="#5A4632", font=font)
    sheet.save(out_path)


def plan_md(brief, pal):
    motifs = "、".join(f"{m['type']}({m.get('accessory','none')}/{m.get('face','happy')})"
                        for m in brief["main_motifs"])
    return f"""# {brief['theme']} · 壁纸方案

- 主题词:{'、'.join(brief.get('keywords', [brief['theme']]))}
- 规格:完整一张 1440×2560(9:16)竖版壁纸,图案整张画布自由排布,不平铺、不四方连图、不重复同一只
- 分层输出:1 张顶层透明前景 + 3 张底部背景({'、'.join(brief['backgrounds'])}),各自单独 PNG+SVG;合成图仅作预览
- 主角:{brief.get('main_count', 20)} 只大小错落(3 只大主角),母题池:{motifs}
- 填空元素:{'、'.join(dict.fromkeys(brief['fillers']))},约 110 个,密度均匀不压脸
- 配色:{brief['palette']} 预设,主色 {' '.join(pal['fills'][:4])},点缀 {' '.join(pal['accent'][:3])},低中饱和暖调
- 手绘规则:轮廓逐段变粗细(提按)+线条抖动+复线+收尖胡须,禁止粗细一致描边;平涂无阴影;极简五官;每只一个记忆点;无文字无水印;母题原创不描摹参考图
"""


def xhs_copy(brief):
    # brief 可带 title/body/tags(分析阶段写好的人话文案);缺省时只用短主题名,
    # 禁止把整串主题关键词塞进标题/标签。
    name = brief.get("short_name") or brief["theme"]
    titles = brief.get("titles") or [f"{name}壁纸来啦", f"一套{name},3 个背景随便换",
                                     f"手绘{name}壁纸,锁屏桌面都好看"]
    body = brief.get("body") or ("完整一张手绘,3 个背景版本,同一个前景换底色。\n"
                                 "喜欢哪张评论区告诉我,原图在后面几张,长按保存就可以用啦。")
    tags = brief.get("tags") or "#壁纸 #手机壁纸 #手绘壁纸 #可爱壁纸 #壁纸分享"
    title_lines = "\n".join(f"{i+1}. {x}" for i, x in enumerate(titles))
    return f"""# 小红书发布文案({brief['theme']})

标题备选:
{title_lines}

正文:
{body}

标签:{tags}

发布检查:封面用 cover-1242x1656.png;发 preview 合成图;发布后把点赞/收藏/评论数记进 数据回流.csv。
"""


def run(brief, out_root):
    pal = PALETTES[brief["palette"]] if isinstance(brief["palette"], str) else brief["palette"]
    bgs = (brief.get("backgrounds") or ["blobs", "warm", "ghost"])[:3]
    brief["backgrounds"] = bgs
    stamp = date.today().strftime("%Y%m%d")
    out = os.path.join(out_root, f"{stamp}-{brief['theme']}")
    os.makedirs(os.path.join(out, "preview"), exist_ok=True)
    report = None
    for attempt in range(5):
        STROKE_WIDTHS.clear()
        fg_svg = os.path.join(out, "foreground-transparent-1440x2560.svg")
        if brief.get("scene"):
            svg_text, mains, fillers = scene_foreground(brief, pal, brief.get("seed", 1) + attempt)
            with open(fg_svg, "w") as f:
                f.write(svg_text)
        else:
            svg_text, mains, fillers = unit_foreground(brief, pal, brief.get("seed", 1) + attempt)
            with open(fg_svg, "w") as f:
                f.write(svg_text)
        fg_png = os.path.join(out, "foreground-transparent-1440x2560.png")
        render_png(fg_svg, fg_png)
        report = qc(fg_png, mains, fillers)
        report["attempt"] = attempt + 1
        if report["pass"]:
            break
    with open(os.path.join(out, "方案.md"), "w") as f:
        f.write(plan_md(brief, pal))
    with open(os.path.join(out, "brief.json"), "w") as f:
        json.dump(brief, f, ensure_ascii=False, indent=2)
    from PIL import Image
    fg_im = Image.open(fg_png).convert("RGBA")
    previews = []
    for i, bg in enumerate(bgs, 1):
        svg_path = os.path.join(out, f"background-{i}-{bg}-1440x2560.svg")
        with open(svg_path, "w") as f:
            f.write(theme_background(i - 1, brief, pal, brief.get("seed", 1)))
        png_path = os.path.join(out, f"background-{i}-{bg}-1440x2560.png")
        render_png(svg_path, png_path)
        # 背景=选取前景图案放大放入背景后高斯模糊(参考图做法),不是渐变色块
        from PIL import ImageFilter, ImageEnhance
        bases = ["#FFF8EA", "#FDF0DC", "#FBF4E6"]
        bg_im = Image.new("RGB", (W, H), bases[(i - 1) % 3])
        scale = [1.9, 2.4, 1.6][(i - 1) % 3]
        big = fg_im.resize((int(W * scale), int(H * scale)), Image.LANCZOS)
        off_x = int((big.width - W) * [0.3, 0.65, 0.5][(i - 1) % 3])
        off_y = int((big.height - H) * [0.25, 0.55, 0.4][(i - 1) % 3])
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        layer.alpha_composite(big, (-off_x, -off_y))
        layer = layer.filter(ImageFilter.GaussianBlur(radius=65))
        alpha = layer.split()[3].point(lambda a: int(a * 0.45))
        layer.putalpha(alpha)
        bg_im = Image.alpha_composite(bg_im.convert("RGBA"), layer).convert("RGB")
        bg_im = bg_im.filter(ImageFilter.GaussianBlur(radius=28))
        bg_im = ImageEnhance.Color(bg_im).enhance(0.88)
        if i == 3:
            # 第三个背景:图案型背景(条纹/格纹/波浪+小元素),每次换花样与配色,跟主题走
            from PIL import ImageDraw
            import random as _r, math
            _rng=_r.Random(brief.get("seed",1)+len(brief.get("theme","")))
            variant=_rng.choice(["stripe_dots","stripe_bows","gingham","wavy"])
            palettes=[("#FFF6EC","#CDE6F5","#FBDCE6"),("#FFF8EE","#D8EAD0","#F6D8C8"),
                      ("#FDF6EE","#F6D8E0","#D8E4F0"),("#FFF6EA","#EADCF2","#FBDCE6")]
            base,c1,c2=_rng.choice(palettes)
            bg_im=Image.new("RGB",(W,H),base)
            d=ImageDraw.Draw(bg_im,"RGBA")
            if variant in ("stripe_dots","stripe_bows"):
                x=0; cols=[c1,base,c2,base]; ci=0
                while x<W:
                    wdt=[86,64,54,64][ci%4]
                    d.rectangle([x,0,x+wdt,H],fill=cols[ci%4])
                    d.line([x+wdt,0,x+wdt,H],fill=c2,width=4)
                    x+=wdt; ci+=1
            elif variant=="gingham":
                step=120
                for gx in range(0,W,step*2):
                    d.rectangle([gx,0,gx+step,H],fill=c1+(90,) if len(c1)==4 else c1)
                for gy in range(0,H,step*2):
                    d.rectangle([0,gy,W,gy+step],fill=c2)
            else:
                for k in range(14):
                    pts=[(k*110+40*math.sin(y/220+k),y) for y in range(0,H+40,40)]
                    d.line(pts,fill=c1 if k%2 else c2,width=42)
            cols2=["#E88A9A","#7AB8D8","#F2C879","#9AC89A","#F6B8C8"]
            if variant=="stripe_bows":
                for gx in range(120,W,240):
                    for gy in range(140,H,300):
                        ox=gx+((gy//300)%2)*110
                        d.polygon([(ox,gy),(ox-34,gy-20),(ox-34,gy+20)],fill="#F6B8C8")
                        d.polygon([(ox,gy),(ox+34,gy-20),(ox+34,gy+20)],fill="#F6B8C8")
                        d.ellipse([ox-9,gy-9,ox+9,gy+9],fill="#E08AA0")
            else:
                for _ in range(130):
                    sx,sy=_rng.uniform(0,W),_rng.uniform(0,H); r=_rng.uniform(8,15)
                    if _rng.random()<0.6:
                        pts=[]
                        for k in range(10):
                            ang=-math.pi/2+k*math.pi/5; rad=r if k%2==0 else r*0.48
                            pts.append((sx+rad*math.cos(ang),sy+rad*math.sin(ang)))
                        d.polygon(pts,fill=_rng.choice(cols2))
                    else:
                        d.ellipse([sx-r*0.6,sy-r*0.6,sx+r*0.6,sy+r*0.6],fill=_rng.choice(cols2))
        bg_im.save(png_path)
        comp = bg_im.convert("RGBA")
        comp.alpha_composite(fg_im)
        prev = os.path.join(out, "preview", f"preview-{i}-{bg}-1440x2560.png")
        comp.convert("RGB").save(prev)
        previews.append(prev)
    cover = Image.open(previews[0]).convert("RGB")
    ch = int(W * 4 / 3)
    cover.crop((0, (H - ch) // 2, W, (H - ch) // 2 + ch)).resize((1242, 1656)).save(
        os.path.join(out, "cover-1242x1656.png"))
    with open(os.path.join(out, "质检报告.json"), "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out, "发布文案.md"), "w") as f:
        f.write(xhs_copy(brief))
    print(f"完成: {out}")
    print(f"质检: {report}")
    print("交付: 1 张透明前景 + 3 张背景(各自 PNG+SVG),preview/ 为合成预览")
    return out, report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="平铺矢量分层壁纸工作流引擎 v2")
    ap.add_argument("--theme", help="主题词,如:圣诞小猫小狗")
    ap.add_argument("--brief", help="brief.json 路径(分析 Agent 提炼结果)")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "output"))
    args = ap.parse_args()
    if args.brief:
        brief = json.load(open(args.brief))
    elif args.theme:
        brief = auto_brief(args.theme)
    else:
        ap.error("需要 --theme 或 --brief")
    run(brief, args.out)
