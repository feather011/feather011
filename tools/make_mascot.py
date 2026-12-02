#!/usr/bin/env python3
"""
生成主页吉祥物「小羽」—— 一只蓝色小外星人的像素画 SVG。
流程:几何光栅化 -> 1px 干净描边 -> 合并横向同色游程 -> 输出 SVG。
带眨眼 + 呼吸浮动动画,prefers-reduced-motion 时自动停。
"""
import math
import sys

W, H = 44, 37
SS = 4

OUTLINE = "#0E1A2B"
FUR     = "#4A8FD4"
FUR_D   = "#2F6BA8"
FUR_L   = "#7FBBEE"
EAR_IN  = "#6B7C9E"
EYE     = "#0D1420"
EYE_RIM = "#24406E"
TONGUE  = "#E0566B"
MOUTH   = "#11182A"
NOSE    = "#1B2A44"
TOOTH   = "#EAF1FA"
EYE_HL  = "#FFFFFF"

grid = [[None] * W for _ in range(H)]


# ---------- 几何 ----------
def ellipse(cx, cy, rx, ry):
    return lambda x, y: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0


def cone(x1, y1, r1, x2, y2, r2):
    """锥形胶囊:在 p1 处半径 r1,在 p2 处半径 r2。用来做外耳这种根部宽、耳尖窄的形状。"""
    dx, dy = x2 - x1, y2 - y1
    ll = dx * dx + dy * dy

    def f(x, y):
        px, py = x - x1, y - y1
        t = 0.0 if ll == 0 else max(0.0, min(1.0, (px * dx + py * dy) / ll))
        r = r1 + (r2 - r1) * t
        qx, qy = px - t * dx, py - t * dy
        return qx * qx + qy * qy <= r * r

    return f


def capsule(x1, y1, x2, y2, r):
    return cone(x1, y1, r, x2, y2, r)


def union(*fs):
    return lambda x, y: any(f(x, y) for f in fs)


def intersect(a, b):
    return lambda x, y: a(x, y) and b(x, y)


def paint(predicate, color):
    rw, rh = W * SS, H * SS
    buf = [[None] * rw for _ in range(rh)]
    for ry in range(rh):
        py = (ry + 0.5) / SS
        row = buf[ry]
        for rx in range(rw):
            px = (rx + 0.5) / SS
            if predicate(px, py):
                row[rx] = color
    for y in range(H):
        for x in range(W):
            counts = {}
            for dy in range(SS):
                row = buf[y * SS + dy]
                for dx in range(SS):
                    c = row[x * SS + dx]
                    if c:
                        counts[c] = counts.get(c, 0) + 1
            if counts:
                grid[y][x] = max(counts.items(), key=lambda kv: kv[1])[0]


# ---------- 部件 ----------
# 头:大而圆,占画面主体
# 头:整个剪影里最宽的部分
# 头:宽大于高,额头饱满,下巴收圆
HEAD = ellipse(22, 19, 17.5, 15)

# 耳:根部宽、耳尖钝圆,贴着头顶左右长出,几乎不超出头的宽度
EAR_L = cone(16.0, 12, 6.0, 6.0, 3.0, 4.2)
EAR_R = cone(28.0, 12, 6.0, 38.0, 3.5, 4.0)
EAR_IN_L = cone(15.5, 11, 3.4, 8.5, 5.0, 2.2)
EAR_IN_R = cone(28.5, 11, 3.4, 35.5, 5.5, 2.0)

# 头顶几撮短毛:只探出 1~2 像素,读作绒毛而不是锯齿
FUR_NUBS = union(
    capsule(15, 6, 15, 3.5, 1.2),
    capsule(21, 5, 21, 2.5, 1.1),
    capsule(27, 6, 27, 3.5, 1.1),
    capsule(31, 8, 31.5, 5.5, 1.0),
)

BODY = union(HEAD, EAR_L, EAR_R, FUR_NUBS)

# 大眼睛:几乎顶到脸的两侧
EYE_L = ellipse(12.8, 16.5, 6.3, 6.0)
EYE_R = ellipse(31.2, 16.5, 6.3, 6.0)

# 鼻 / 嘴:嘴几乎横贯整张脸,位置偏下
NOSE_E = ellipse(22, 23.8, 2.2, 1.8)
MOUTH_E = ellipse(22, 28.5, 12.0, 4.0)

# 1) 主体
paint(BODY, FUR)
# 2) 耳内
paint(EAR_IN_L, EAR_IN)
paint(EAR_IN_R, EAR_IN)
# 3) 只在下颌留一点暗部,额头保持平涂(像素画里大面积高光会显脏)
paint(intersect(HEAD, ellipse(33, 36, 12, 9)), FUR_D)
# 4) 五官
paint(union(EYE_L, EYE_R), EYE)
paint(ellipse(11.0, 14.2, 2.1, 2.3), EYE_HL)
paint(ellipse(29.4, 14.2, 2.1, 2.3), EYE_HL)
paint(ellipse(16.2, 20.8, 2.5, 1.3), EYE_RIM)
paint(ellipse(34.6, 20.8, 2.5, 1.3), EYE_RIM)
paint(NOSE_E, NOSE)
paint(MOUTH_E, MOUTH)
# 舌头必须完全落在口腔内,否则会糊成一块红斑
paint(intersect(ellipse(22, 30.5, 6.8, 2.4), MOUTH_E), TONGUE)
# 牙:一条横在嘴顶的窄白边(而不是两坨贴在嘴角)
paint(intersect(ellipse(22, 26.5, 5.6, 0.7), MOUTH_E), TOOTH)

# 5) 1px 描边:只沿主体外轮廓,脸内部不描
filled = [[grid[y][x] is not None for x in range(W)] for y in range(H)]
body_mask = [[False] * W for _ in range(H)]
bw, bh = W * SS, H * SS
bm = [[False] * bw for _ in range(bh)]
for ry in range(bh):
    py = (ry + 0.5) / SS
    for rx in range(bw):
        px = (rx + 0.5) / SS
        if BODY(px, py):
            bm[ry][rx] = True
for y in range(H):
    for x in range(W):
        for dy in range(SS):
            for dx in range(SS):
                if bm[y * SS + dy][x * SS + dx]:
                    body_mask[y][x] = True

for y in range(H):
    for x in range(W):
        if grid[y][x] is not None:
            continue
        near = False
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                nx, ny = x + dx, y + dy
                if 0 <= nx < W and 0 <= ny < H and body_mask[ny][nx]:
                    near = True
        if near:
            grid[y][x] = OUTLINE

# ---------- 输出 ----------
def runs(color):
    out = []
    for y in range(H):
        x = 0
        while x < W:
            if grid[y][x] == color:
                x2 = x
                while x2 + 1 < W and grid[y][x2 + 1] == color:
                    x2 += 1
                out.append((x, y, x2 - x + 1, 1))
                x = x2 + 1
            else:
                x += 1
    return out


colors = []
for y in range(H):
    for x in range(W):
        c = grid[y][x]
        if c and c not in colors:
            colors.append(c)

EYE_GROUP = {EYE, EYE_HL, EYE_RIM}
s = []
s.append('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="小羽 — Feather 的蓝色小外星人吉祥物">' % (W, H, W * 8, H * 8))
s.append('<style>')
s.append('.idle{animation:idle 3.8s ease-in-out infinite;transform-box:fill-box;transform-origin:50% 88%}')
s.append('@keyframes idle{0%,100%{transform:translateY(0) rotate(-.7deg)}50%{transform:translateY(-2px) rotate(.7deg)}}')
s.append('.eyes{animation:blink 5.2s infinite;transform-box:fill-box;transform-origin:50% 52%}')
s.append('@keyframes blink{0%,87%,100%{transform:scaleY(1)}91%{transform:scaleY(.07)}95%{transform:scaleY(1)}}')
s.append('@media (prefers-reduced-motion: reduce){.idle,.eyes{animation:none}}')
s.append('</style>')
s.append('<g class="idle">')
for c in colors:
    if c in EYE_GROUP:
        continue
    rs = runs(c)
    if rs:
        s.append('<g fill="%s">' % c)
        for (x, y, w, h) in rs:
            s.append('<rect x="%d" y="%d" width="%d" height="%d"/>' % (x, y, w, h))
        s.append('</g>')
s.append('<g class="eyes">')
for c in [EYE, EYE_HL, EYE_RIM]:
    rs = runs(c)
    if rs:
        s.append('<g fill="%s">' % c)
        for (x, y, w, h) in rs:
            s.append('<rect x="%d" y="%d" width="%d" height="%d"/>' % (x, y, w, h))
        s.append('</g>')
s.append('</g>')
s.append('</g>')
s.append('</svg>')

out = "\n".join(s)
path = sys.argv[1] if len(sys.argv) > 1 else "mascot.svg"
with open(path, "w", encoding="utf-8") as f:
    f.write(out)
print("wrote %s (%d bytes, %d colors)" % (path, len(out), len(colors)))

# ASCII 预览:快速看形,不用等渲染
KEY = {OUTLINE: "#", FUR: "B", FUR_D: "d", FUR_L: "l", EAR_IN: "e",
       EYE: "K", EYE_RIM: "r", EYE_HL: "W", TONGUE: "R", MOUTH: "M",
       NOSE: "N", TOOTH: "T"}
if "--ascii" in sys.argv:
    print("+" + "-" * W + "+")
    for y in range(H):
        row = "".join(KEY.get(grid[y][x], ".") for x in range(W))
        print("|" + row + "|")
    print("+" + "-" * W + "+")
