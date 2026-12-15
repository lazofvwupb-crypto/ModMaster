# -*- coding: utf-8 -*-
"""生成抖音竖屏 9:16 首帧图（1080x1920）：背景 + 标题 + 截图卡片 + 标签 + 页脚。
输入截图：promo/screenshots/；输出：promo/frames/*.png。
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(r"D:\GenshinPS\ModMaster")
SHOT = ROOT / "promo" / "screenshots"
OUT = ROOT / "promo" / "frames"
OUT.mkdir(parents=True, exist_ok=True)

W, H = 1080, 1920
F_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
F_REG = r"C:\Windows\Fonts\msyh.ttc"
F_LIGHT = r"C:\Windows\Fonts\msyhl.ttc"

WHITE = (245, 248, 252)
DIM = (158, 174, 196)
ORANGE = (255, 138, 60)
ORANGE_LT = (255, 176, 118)
BLUE = (82, 140, 255)


def font(path, size):
    return ImageFont.truetype(path, size)


def make_bg(top=(10, 16, 26), mid=(13, 22, 38), bottom=(6, 10, 17)):
    img = Image.new("RGB", (W, H), top)
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        if t < 0.55:
            k = t / 0.55
            c = tuple(int(top[i] + (mid[i] - top[i]) * k) for i in range(3))
        else:
            k = (t - 0.55) / 0.45
            c = tuple(int(mid[i] + (bottom[i] - mid[i]) * k) for i in range(3))
        d.line([(0, y), (W, y)], fill=c)

    def glow(cx, cy, r, color, alpha):
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        ld.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color + (alpha,))
        layer = layer.filter(ImageFilter.GaussianBlur(r * 0.42))
        return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")

    img = glow(940, 150, 430, (255, 122, 47), 54)
    img = glow(90, 640, 480, (46, 107, 255), 58)
    img = glow(1000, 1700, 420, (255, 122, 47), 34)
    # 细网格点装饰
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for gy in range(70, H, 64):
        for gx in range(40, W, 64):
            od.ellipse([gx - 1, gy - 1, gx + 1, gy + 1], fill=(255, 255, 255, 16))
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    return img


def text_w(draw, text, f):
    return draw.textlength(text, font=f)


def fit_font(draw, text, path, start, max_w, min_size=40):
    size = start
    while size > min_size:
        f = font(path, size)
        if text_w(draw, text, f) <= max_w:
            return f
        size -= 2
    return font(path, min_size)


def draw_text(draw, xy, text, f, fill, shadow=True):
    x, y = xy
    if shadow:
        draw.text((x + 2, y + 3), text, font=f, fill=(0, 0, 0, 120))
    draw.text((x, y), text, font=f, fill=fill)


def paste_card(base, path, max_w, max_h=None, radius=26, shadow=26, y_center=None, top=None):
    """把截图缩放为圆角卡片贴到 base 上，返回 (top, bottom)。"""
    im = Image.open(path).convert("RGBA")
    scale = max_w / im.width
    if max_h is not None and im.height * scale > max_h:
        scale = max_h / im.height
    nw, nh = int(im.width * scale), int(im.height * scale)
    im = im.resize((nw, nh), Image.LANCZOS)

    mask = Image.new("L", (nw, nh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, nw - 1, nh - 1], radius=radius, fill=255)
    im.putalpha(mask)

    if y_center is None:
        top = top if top is not None else 600
    else:
        top = int(y_center - nh / 2)
    left = (W - nw) // 2

    # 阴影
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle([left + 4, top + shadow // 2, left + nw - 4, top + nh + shadow // 2], radius=radius + 6,
                         fill=(0, 0, 0, 150))
    sh = sh.filter(ImageFilter.GaussianBlur(shadow))
    base = Image.alpha_composite(base.convert("RGBA"), sh).convert("RGBA")

    # 外发光描边
    bd = Image.new("RGBA", (nw + 8, nh + 8), (0, 0, 0, 0))
    ImageDraw.Draw(bd).rounded_rectangle([0, 0, nw + 7, nh + 7], radius=radius + 4, fill=(255, 255, 255, 34))
    bd = bd.filter(ImageFilter.GaussianBlur(4))
    base.alpha_composite(bd, (left - 4, top - 4))
    base.alpha_composite(im, (left, top))

    dr = ImageDraw.Draw(base)
    dr.rounded_rectangle([left, top, left + nw - 1, top + nh - 1], radius=radius, outline=(255, 255, 255, 60), width=2)
    return base.convert("RGB"), top, top + nh


def draw_header(img, d, right_tag="开源免费"):
    icon = Image.open(ROOT / "assets" / "icon-64.png").convert("RGBA").resize((56, 56), Image.LANCZOS)
    img.paste(icon, (56, 70), icon)
    f = font(F_BOLD, 34)
    d.text((128, 80), "ModMaster", font=f, fill=WHITE)
    ff = font(F_REG, 22)
    d.text((128 + int(text_w(d, "ModMaster", f)) + 16, 90), "原神 Mod 智能修复大师  ·  v1.1.6", font=ff, fill=DIM)
    # 右上角标签
    ft = font(F_BOLD, 24)
    tw = int(text_w(d, right_tag, ft))
    x1 = W - 56
    x0 = x1 - tw - 36
    d.rounded_rectangle([x0, 76, x1, 76 + 42], radius=21, fill=(255, 122, 47, 36), outline=(255, 138, 60, 170), width=2)
    d.text((x0 + 18, 83), right_tag, font=ft, fill=(255, 186, 130))


def draw_headline(d, lines_y, lines, max_w=960, sizes=(88, 80), gap=18):
    """lines: [(text, color, size_override|None)] 返回下一行 y。"""
    y = lines_y
    for text, color, *rest in lines:
        size = rest[0] if rest else sizes[0]
        f = fit_font(d, text, F_BOLD, size, max_w, 44)
        draw_text(d, (64, y), text, f, color)
        y += f.size + gap
    return y


def draw_sub(d, y, text, max_w=960, size=38, color=DIM, gap=10):
    f = fit_font(d, text, F_REG, size, max_w, 26)
    draw_text(d, (64, y), text, f, color, shadow=False)
    return y + f.size + gap


def draw_chips(d, y, chips, accent_first=False, max_w=960):
    x = 64
    cy = y
    f = font(F_BOLD, 28)
    h = 54
    pad = 24
    gapx, gapy = 14, 14
    for i, chip in enumerate(chips):
        tw = int(text_w(d, chip, f))
        w = tw + pad * 2
        if x + w > 64 + max_w:
            x = 64
            cy += h + gapy
        accent = accent_first and i == 0
        if accent:
            d.rounded_rectangle([x, cy, x + w, cy + h], radius=27, fill=(255, 122, 47, 44), outline=(255, 138, 60, 180), width=2)
            d.text((x + pad, cy + 9), chip, font=f, fill=ORANGE_LT)
        else:
            d.rounded_rectangle([x, cy, x + w, cy + h], radius=27, fill=(255, 255, 255, 16), outline=(255, 255, 255, 46), width=2)
            d.text((x + pad, cy + 9), chip, font=f, fill=(216, 226, 239))
        x += w + gapx
    return cy + h


def draw_bullets(d, y, bullets, max_w=960):
    """要点列表：橙色圆点 + 加粗标题 + 说明行。"""
    ft = font(F_BOLD, 32)
    fd = font(F_REG, 27)
    for title, desc in bullets:
        # 圆点
        d.ellipse([68, y + 14, 86, y + 32], fill=ORANGE)
        draw_text(d, (102, y), title, ft, WHITE)
        draw_text(d, (102, y + 44), desc, fd, DIM, shadow=False)
        y += 98
    return y


def draw_footer(d, text, color=(120, 138, 162), size=26, y=1832):
    f = font(F_REG, size)
    tw = text_w(d, text, f)
    d.text(((W - tw) / 2, y), text, font=f, fill=color)


def make_frame(name, headline, sub, cards, chips=None, footer="GitHub · lazofvwupb-crypto/ModMaster",
               bg=None, head_y=196, card_gap=40, sub_size=38, accent_first=False, right_tag="开源免费",
               footer_color=(120, 138, 162), bullets=None):
    img = make_bg() if bg is None else bg.copy()
    d = ImageDraw.Draw(img)
    draw_header(img, d, right_tag)
    y = draw_headline(d, head_y, headline)
    if sub:
        y = draw_sub(d, y + 6, sub, size=sub_size)
    if cards:
        y = y + card_gap
        for c in cards:
            if isinstance(c, tuple):
                path, w = c[0], c[1]
                mh = c[2] if len(c) > 2 else None
            else:
                path, w, mh = c, 980, None
            img, top, bottom = paste_card(img, SHOT / path, w, max_h=mh, top=y)
            d = ImageDraw.Draw(img)
            y = bottom + 26
    if chips:
        y = draw_chips(d, y + 10, chips, accent_first=accent_first)
    if bullets:
        y = draw_bullets(d, y + 62, bullets)
    draw_footer(d, footer, color=footer_color)
    out = OUT / name
    img.save(out, "PNG")
    return out


def make_cta():
    img = make_bg(top=(9, 14, 23), mid=(12, 21, 36), bottom=(5, 9, 15))
    d = ImageDraw.Draw(img)
    draw_header(img, d, "开源免费")
    # 大图标（带发光）
    icon = Image.open(ROOT / "assets" / "icon.png").convert("RGBA")
    icon = icon.resize((320, 320), Image.LANCZOS)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rounded_rectangle([(W - 320) // 2 - 30, 300 - 30, (W + 320) // 2 + 30, 300 + 320 + 30], radius=90,
                         fill=(255, 122, 47, 90))
    glow = glow.filter(ImageFilter.GaussianBlur(60))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    img.paste(icon, ((W - 320) // 2, 300), icon)
    d = ImageDraw.Draw(img)
    f1 = font(F_BOLD, 108)
    t1 = "ModMaster"
    d.text(((W - text_w(d, t1, f1)) / 2, 690), t1, font=f1, fill=WHITE)
    f2 = font(F_BOLD, 56)
    t2 = "原神 Mod 智能修复大师"
    d.text(((W - text_w(d, t2, f2)) / 2, 840), t2, font=f2, fill=ORANGE)
    f3 = fit_font(d, "开源免费 · 本地运行 · 自动备份 · 一键回滚", F_REG, 36, 960)
    t3 = "开源免费 · 本地运行 · 自动备份 · 一键回滚"
    d.text(((W - text_w(d, t3, f3)) / 2, 940), t3, font=f3, fill=DIM)
    chips = ["变绿 / 撕裂 一键修", "角色查重", "多版本切换", "按键说明", "生效检测", "INI 编辑器"]
    y = 1040
    x = 64
    f = font(F_BOLD, 32)
    for chip in chips:
        tw = int(text_w(d, chip, f))
        w = tw + 52
        if x + w > 1016:
            x = 64
            y += 72
        d.rounded_rectangle([x, y, x + w, y + 64], radius=32, fill=(255, 255, 255, 18), outline=(255, 255, 255, 52), width=2)
        d.text((x + 26, y + 12), chip, font=f, fill=(224, 232, 242))
        x += w + 16
    # 下载引导条
    bar_y = y + 130
    fbig = font(F_BOLD, 44)
    txt = "GitHub 搜：lazofvwupb-crypto/ModMaster"
    tw = int(text_w(d, txt, fbig))
    d.rounded_rectangle([(W - (tw + 90)) / 2, bar_y, (W + tw + 90) / 2, bar_y + 100], radius=50,
                        fill=(255, 122, 47, 46), outline=(255, 138, 60, 210), width=2)
    d.text(((W - tw) / 2, bar_y + 22), txt, font=fbig, fill=(255, 205, 165))
    f4 = font(F_REG, 30)
    t4 = "下载方式见评论区置顶 · 关注不迷路"
    d.text(((W - text_w(d, t4, f4)) / 2, bar_y + 140), t4, font=f4, fill=DIM)
    draw_footer(d, "Windows 10 / 11  ·  本地运行  ·  源码可审  ·  MIT License", y=1832)
    img.save(OUT / "07_cta_9x16.png", "PNG")
    return OUT / "07_cta_9x16.png"


def main():
    frames = {}

    frames["00"] = make_frame(
        "00_cover_9x16.png",
        [("Mod 又变绿、撕裂？", WHITE, 96), ("一个软件全修好", ORANGE, 96)],
        "ModMaster · 原神 Mod 智能修复大师 · 本地开源",
        ["02_main.png"],
        chips=["变绿", "撕裂", "角色查重", "版本切换", "按键说明", "生效检测"],
        bullets=[
            ("一键扫描修复", "哈希 · 撕裂 · INI · ORFix 变绿 一次修完"),
            ("角色查重 · 多版本切换", "一个角色只留一份；多版本包自动合并成一个文件夹"),
            ("按键说明 · 生效检测", "游戏里按什么键、到底生效没，一目了然"),
        ],
        footer="GitHub · lazofvwupb-crypto/ModMaster", accent_first=True,
    )

    frames["01"] = make_frame(
        "01_pain_9x16.png",
        [("原神 7.2 一更新", WHITE, 92), ("Mod 怎么又变绿了？", ORANGE, 96)],
        "人物整片发绿 · 模型撕裂 · 换形态一半正常一半绿",
        ["01_klee_green.jpg"],
        chips=None,
        bullets=[
            ("变绿", "6.1+ 贴图槽位变了，缺 ORFix / NNFix 就会整片发绿"),
            ("撕裂 / 错位", "哈希没映射到 7.2、顶点数不对、同角色多份 Mod 互抢"),
            ("切换形态一半绿", "多形态分支没逐分支补 ORFix → 现在自动逐分支补全"),
        ],
        footer="↓ 别急，30 秒教你全修好", footer_color=(255, 186, 130),
    )

    frames["02"] = make_frame(
        "02_intro_9x16.png",
        [("ModMaster", ORANGE, 104), ("原神 Mod 智能修复大师", WHITE, 78)],
        "本地运行 · 开源免费 · 拖进去就行",
        ["02_main.png"],
        chips=["哈希修复", "撕裂结构", "INI 智能编辑", "ORFix 防变绿", "角色查重", "切换版本", "按键说明", "生效检测"],
        bullets=[
            ("拖进去就行", "zip / 7z / 文件夹 / 单个 .ini 都支持，自动识别单模多模"),
            ("自动备份 · 可回滚", "修改前先备份，后悔了随时一键还原"),
            ("本地运行 · 开源免费", "不上传文件，源码可审，无广告无内购"),
        ],
    )

    frames["03"] = make_frame(
        "03_fix_9x16.png",
        [("一键扫描 自动修复", WHITE, 90), ("先备份 · 可回滚 · 出报告", ORANGE, 78)],
        "哈希映射到 7.2 · 撕裂结构 · 贴图槽位 · ORFix 逐分支补全",
        ["07_fix_result.png"],
        chips=["自动备份", "一键回滚", "Markdown 报告", "逐分支补全"],
        bullets=[
            ("哈希映射到 7.2", "旧版本哈希自动换成新哈希，覆盖 4.1 ~ 7.2"),
            ("撕裂结构自检", "补全 VertexLimitRaise 顶点数 / 步长，检查 IB / 缓冲缺失"),
            ("槽位 / ORFix 逐分支", "旧 2/3/4 槽 → NNFix；新 3 槽 → ORFix；face 段不补"),
        ],
        accent_first=True,
    )

    frames["04"] = make_frame(
        "04_duplicates_9x16.png",
        [("一个角色 只留一份 Mod", WHITE, 84), ("同角色自动查重 · 一键切换", ORANGE, 76)],
        "不删除文件，只停用 · 随时切回",
        ["03_duplicates.png"],
        chips=["导入查重弹窗", "一键切换到此", "移入回收站"],
        bullets=[
            ("导入同角色 → 弹窗四选一", "禁用旧版并导入 / 删除旧版并导入 / 暂不导入 / 仍然导入"),
            ("同角色组自动列出", "谁启用、谁禁用、是否冲突，一眼看清"),
            ("切换不删文件", "只加 DISABLED 前缀；想切回随时点一下"),
        ],
        accent_first=True,
    )

    frames["05"] = make_frame(
        "05_versions_keys_9x16.png",
        [("多版本包 = 一个文件夹", WHITE, 84), ("切换版本 · 按键自由换形态", ORANGE, 74)],
        "4 个版本只启用 1 个不撕裂；游戏内按键直接切形态",
        [("05_switch_version.png", 660, 540), ("06_keys.png", 760, 470)],
        chips=["切换版本", "按键说明（自动识别）", "逐分支 ORFix"],
        accent_first=True,
    )

    frames["06"] = make_frame(
        "06_effective_9x16.png",
        [("改完到底生效没？", WHITE, 92), ("读日志 直接告诉你", ORANGE, 88)],
        "已加载 / 未加载 / 已禁用 · 每条都带证据",
        ["04_effective.png"],
        chips=["生效 13 / 13", "未加载 0", "F10 一键重载"],
        bullets=[
            ("读 d3d11_log.txt 判断", "已加载 / 未加载 / 已禁用，每条带证据"),
            ("新修复标「待重启验证」", "按 F10 重载后再检测一次即可确认"),
            ("一键 F10 重载", "不用切回游戏，软件里直接发按键"),
        ],
        accent_first=True,
    )

    frames["07"] = make_cta()
    for k, v in frames.items():
        print(k, v.name, v.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
