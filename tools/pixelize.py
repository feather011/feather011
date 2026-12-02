#!/usr/bin/env python3
"""
参考图 -> 像素画 SVG(自带眨眼 / 呼吸动效)

用法:
    python tools/pixelize.py <输入图> <输出.svg> [选项]

    --grid N      目标高度(像素格数),默认 72
    --head        只保留头部(含耳朵),自动裁切
    --body        保留全身(默认)
    --scale N     输出 SVG 的放大倍数(默认 8)
    --preview PNG 同时导出一张 PNG 预览

管线:
    1. 去背:接近纯白的像素转透明
    2. 裁到内容边界
    3. BOX 降采样到像素网格(保留硬边像素观感)
    4. 最近色量化到固定调色板
    5. 1px 描边:所有与实体相邻的空白格补一圈轮廓色
    6. 眼睛识别:在暗色连通域里找出上方最大的两个,单独分组做眨眼动画
"""
import argparse
import os
import sys
from collections import deque

import numpy as np
from PIL import Image

# 调色板:角色本体用蓝系,内耳用藕紫,轮廓用近黑
PALETTE = {
    "outline": (11, 18, 32),
    "navy":    (26, 40, 92),
    "shadow":  (44, 86, 152),
    "body":    (61, 126, 200),
    "body_lt": (99, 168, 213),
    "belly":   (143, 203, 232),
    "eye_wht": (124, 200, 240),
    "white":   (255, 255, 255),
    "mauve":   (168, 126, 150),
    "mauve_d": (134, 96, 118),
    "tongue":  (217, 85, 107),
}
NAMES = list(PALETTE.keys())
# 必须用 int32/float:平方距离求和最大 3*255^2 ≈ 195075,超过 int16 上限会溢出导致映射错乱
RGB = np.array([PALETTE[n] for n in NAMES], dtype=np.int32)


def load_and_cut(path):
    """读图、去掉近白背景、裁到内容边界。返回 RGBA numpy 数组。"""
    im = Image.open(path).convert("RGBA")
    arr = np.array(im).astype(np.int16)
    rgb, alpha = arr[..., :3], arr[..., 3]

    # 近白 -> 透明。阈值放宽一点,顺手吃掉抗锯齿白边
    near_white = (rgb.min(axis=2) > 232)
    alpha = np.where(near_white, 0, alpha)

    ys, xs = np.nonzero(alpha > 8)
    if len(xs) == 0:
        raise SystemExit("整张图都被判定为背景,无法处理")
    pad = 2
    y0, y1 = max(0, ys.min() - pad), min(arr.shape[0], ys.max() + 1 + pad)
    x0, x1 = max(0, xs.min() - pad), min(arr.shape[1], xs.max() + 1 + pad)

    out = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.uint8)
    out[..., :3] = np.clip(rgb[y0:y1, x0:x1], 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(alpha[y0:y1, x0:x1], 0, 255).astype(np.uint8)
    return out


def to_grid(rgba, target_h):
    """BOX 降采样到像素网格,保留硬边观感。"""
    im = Image.fromarray(rgba, "RGBA")
    w, h = im.size
    gh = target_h
    gw = max(1, int(round(target_h * w / h)))
    small = im.resize((gw, gh), Image.BOX)
    return np.array(small)


def quantize(grid):
    """每个不透明像素映射到调色板里最近的颜色。返回 (索引网格, 透明掩码)。"""
    h, w, _ = grid.shape
    idx = np.full((h, w), -1, dtype=np.int16)
    rgb = grid[..., :3].astype(np.int32)
    alpha = grid[..., 3]
    solid = alpha > 110

    ys, xs = np.nonzero(solid)
    if len(ys):
        px = rgb[ys, xs]
        d = ((px[:, None, :] - RGB[None, :, :]) ** 2).sum(axis=2)
        idx[ys, xs] = d.argmin(axis=1)
    return idx, solid


def add_outline(idx, solid):
    """给剪影补一圈 1px 轮廓色(不碰已有实体)。"""
    h, w = idx.shape
    out = idx.copy()
    oi = NAMES.index("outline")
    for y in range(h):
        for x in range(w):
            if solid[y, x]:
                continue
            hit = False
            for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and solid[ny, nx]:
                    hit = True
                    break
            if hit:
                out[y, x] = oi
    return out


def components(mask):
    """连通域标记,返回 [(像素数, [(y,x), ...]), ...] 按面积降序。"""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    comps = []
    for y in range(h):
        for x in range(w):
            if not mask[y, x] or seen[y, x]:
                continue
            q = deque([(y, x)])
            seen[y, x] = True
            cells = []
            while q:
                cy, cx = q.popleft()
                cells.append((cy, cx))
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1),
                               (-1, -1), (-1, 1), (1, -1), (1, 1)):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
            comps.append(cells)
    comps.sort(key=len, reverse=True)
    return comps


def find_eyes(grid, idx, solid):
    """
    在量化前的原始图上找暗色连通域:两只眼睛应该是上方最大的两块。
    返回两只眼睛的像素集合(网格坐标)。
    """
    h, w = grid.shape[0], grid.shape[1]
    rgb = grid[..., :3].astype(np.float32)
    lum = rgb.mean(axis=2)
    dark = (lum < 72) & solid

    total = h * w
    comps = components(dark)
    picked = []
    for cells in comps:
        if len(cells) < total * 0.0006 or len(cells) > total * 0.10:
            continue
        ys = [c[0] for c in cells]
        cx = [c[1] for c in cells]
        y0, y1 = min(ys), max(ys)
        x0, x1 = min(cx), max(cx)
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        # 排除横跨整幅的躯干轮廓(太宽或太高)
        if bw > w * 0.45 or bh > h * 0.45:
            continue
        ccx = (x0 + x1) / 2
        # 排除正中轴上的块(那是鼻子,不是眼睛)
        if abs(ccx - w / 2) < w * 0.09:
            continue
        # 眼睛在画面上半部分
        if (y0 + y1) / 2 > h * 0.60:
            continue
        picked.append((cells, x0, x1, y0, y1))
        if len(picked) == 2:
            break

    # 只挑左右分开的两个(排除上下叠着的)
    if len(picked) == 2:
        (c0, x0a, x1a, y0a, y1a), (c1, x0b, x1b, y0b, y1b) = picked
        if abs(((x0a + x1a) / 2) - ((x0b + x1b) / 2)) < w * 0.05:
            return []
        return [set(c0), set(c1)]
    return []


def synthesize_glints(idx, eyes):
    """
    主动补画眼睛高光。

    原始素材里那点白色高光往往只占瞳孔很小的面积,BOX 降采样一平均就被稀释掉了,
    结果瞳孔变成一颗死黑豆。这里按像素画师的习惯,直接在瞳孔左上方补一小块白,
    并把它并入"眼睛组",眨眼时跟着一起压扁。
    """
    white_idx = NAMES.index("white")
    added = set()
    for cells in eyes:
        ys = [c[0] for c in cells]
        xs = [c[1] for c in cells]
        y0, y1 = min(ys), max(ys)
        x0, x1 = min(xs), max(xs)
        w = x1 - x0 + 1
        h = y1 - y0 + 1

        # 高光相对瞳孔中心定位(而不是包围盒左上角),左右两只才会对称
        gw = max(1, int(round(w * 0.28)))
        gh = max(1, int(round(h * 0.28)))
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        gx = int(round(cx - w * 0.22))
        gy = int(round(cy - h * 0.22))

        for y in range(gy, min(gy + gh, y1 + 1)):
            for x in range(gx, min(gx + gw, x1 + 1)):
                idx[y, x] = white_idx
                added.add((y, x))
    return added


def emit(idx, solid, eye_mask, scale, out_path, preview_path=None):
    h, w = idx.shape
    svg = []
    svg.append('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" '
               'role="img" aria-label="蓝色小外星人吉祥物">' % (w, h, w * scale, h * scale))
    svg.append('<title>蓝色小外星人吉祥物</title>')
    svg.append('<style>')
    svg.append('.bob{animation:bob 4.4s ease-in-out infinite}')
    svg.append('@keyframes bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-2px)}}')
    svg.append('.eyes{animation:blink 5.6s infinite;transform-box:fill-box;transform-origin:50% 50%}')
    svg.append('@keyframes blink{0%,86%,100%{transform:scaleY(1)}90%{transform:scaleY(.07)}94%{transform:scaleY(1)}}')
    svg.append('@media (prefers-reduced-motion: reduce){.bob,.eyes{animation:none}}')
    svg.append('</style>')
    svg.append('<g class="bob">')

    eye_set = set()
    for s in eye_mask:
        eye_set |= s

    def runs(pred):
        out = []
        for y in range(h):
            x = 0
            while x < w:
                if pred(y, x):
                    x2 = x
                    while x2 + 1 < w and pred(y, x2 + 1):
                        x2 += 1
                    out.append((x, y, x2 - x + 1, 1))
                    x = x2 + 1
                else:
                    x += 1
        return out

    body_colors = []
    for n in NAMES:
        if n not in body_colors:
            body_colors.append(n)

    # 非眼睛部分
    for ci, n in enumerate(body_colors):
        if n in ("outline",) and eye_set:
            pass
        rs = runs(lambda y, x, ci=ci: idx[y, x] == ci and (y, x) not in eye_set)
        if rs:
            svg.append('<g fill="%s">' % "#%02X%02X%02X" % PALETTE[n])
            for (x, y, ww, hh) in rs:
                svg.append('<rect x="%d" y="%d" width="%d" height="%d"/>' % (x, y, ww, hh))
            svg.append('</g>')

    # 眼睛组(单独分组,做眨眼)
    if eye_set:
        svg.append('<g class="eyes">')
        for ci, n in enumerate(body_colors):
            rs = runs(lambda y, x, ci=ci: idx[y, x] == ci and (y, x) in eye_set)
            if rs:
                svg.append('<g fill="%s">' % "#%02X%02X%02X" % PALETTE[n])
                for (x, y, ww, hh) in rs:
                    svg.append('<rect x="%d" y="%d" width="%d" height="%d"/>' % (x, y, ww, hh))
                svg.append('</g>')
        svg.append('</g>')

    svg.append('</g>')
    svg.append('</svg>')
    text = "\n".join(svg)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)

    if preview_path:
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        px = im.load()
        for y in range(h):
            for x in range(w):
                ci = idx[y, x]
                if ci >= 0:
                    r, g, b = PALETTE[NAMES[ci]]
                    px[x, y] = (r, g, b, 255)
        im = im.resize((w * scale, h * scale), Image.NEAREST)
        im.save(preview_path)

    return w, h, len(eye_set)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--grid", type=int, default=72)
    ap.add_argument("--head", action="store_true")
    ap.add_argument("--scale", type=int, default=8)
    ap.add_argument("--preview", default=None)
    args = ap.parse_args()

    rgba = load_and_cut(args.src)
    grid = to_grid(rgba, args.grid)
    idx, solid = quantize(grid)
    eyes = find_eyes(grid, idx, solid)

    if args.head and eyes:
        # 以眼睛为基准裁出头部:上边界留耳朵,下边界到眼睛下沿再往下 1.6 倍眼高
        ys = [c[0] for s in eyes for c in s]
        xs = [c[1] for s in eyes for c in s]
        eye_bottom = max(ys)
        eye_h = max(ys) - min(ys) + 1
        y_cut = min(grid.shape[0] - 1, int(eye_bottom + eye_h * 1.9))
        grid = grid[:y_cut, :]
        idx = idx[:y_cut, :]
        solid = solid[:y_cut, :]
        eyes = [{(y, x) for (y, x) in s if y < y_cut} for s in eyes]
        eyes = [s for s in eyes if s]

    # 补画瞳孔高光,并把高光并入眼睛组(眨眼时一起压扁)
    glints = synthesize_glints(idx, eyes)
    eyes = [s | glints for s in eyes]

    idx = add_outline(idx, solid)
    w, h, neye = emit(idx, solid, eyes, args.scale, args.dst, args.preview)
    print("wrote %s  grid=%dx%d  eye_px=%d  eyes=%d  glint=%d" %
          (args.dst, w, h, neye, len(eyes), len(glints)))


if __name__ == "__main__":
    main()
