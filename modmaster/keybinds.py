"""游戏内切换按键解析：从 Mod 的 INI [Key...] 节里读出按键、动作与功能。

3DMigoto 的按键配置形如：

    [KeySwap]
    condition = $active == 1
    key = VK_RIGHT
    back = VK_LEFT
    type = cycle
    $swapvar = 0,1,2,3

本模块把这些节解析成可读条目（按键、类型、变量、可选值、含义、条件），
供 ModMaster 在详情区、「⌨ 按键说明」弹窗和「🔀 切换版本」弹窗里展示。
纯读取，不修改任何文件。
"""
from __future__ import annotations

import re
from pathlib import Path

_SECTION_RE = re.compile(r"(?ms)^\[([^\]]+)\]\s*$(.*?)(?=^\[|\Z)")
_MERGED_RE = re.compile(r"^\s*;\s*Merged Mod\s*:\s*(.+)$", re.MULTILINE)

# ------------------------------------------------------------------ 按键名 → 显示
_KEY_LABELS: dict[str, str] = {
    "VK_RIGHT": "→", "VK_LEFT": "←", "VK_UP": "↑", "VK_DOWN": "↓",
    "VK_SPACE": "空格", "VK_RETURN": "回车", "VK_ESCAPE": "Esc",
    "VK_TAB": "Tab", "VK_BACK": "退格", "VK_DELETE": "Del",
    "VK_INSERT": "Ins", "VK_HOME": "Home", "VK_END": "End",
    "VK_PRIOR": "PgUp", "VK_NEXT": "PgDn",
    "VK_SHIFT": "Shift", "VK_CONTROL": "Ctrl", "VK_MENU": "Alt",
    "VK_LBUTTON": "鼠标左键", "VK_RBUTTON": "鼠标右键", "VK_MBUTTON": "鼠标中键",
    "VK_ADD": "小键盘+", "VK_SUBTRACT": "小键盘-", "VK_MULTIPLY": "小键盘*",
    "VK_DIVIDE": "小键盘/", "VK_DECIMAL": "小键盘.",
    "VK_OEM_1": ";", "VK_OEM_2": "/", "VK_OEM_3": "`", "VK_OEM_4": "[",
    "VK_OEM_5": "\\", "VK_OEM_6": "]", "VK_OEM_7": "'", "VK_OEM_COMMA": ",",
    "VK_OEM_PERIOD": ".", "VK_OEM_MINUS": "-", "VK_OEM_PLUS": "=",
    "control": "Ctrl", "shift": "Shift", "alt": "Alt", "no_modifiers": "",
}
for _i in range(1, 25):
    _KEY_LABELS[f"VK_F{_i}"] = f"F{_i}"
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    _KEY_LABELS[f"VK_{_c}"] = _c
for _i in range(10):
    _KEY_LABELS[f"VK_NUMPAD{_i}"] = f"小键盘{_i}"

# 3DMigoto 的按键类型
_TYPE_LABELS = {
    "cycle": "循环切换",
    "toggle": "开关切换",
    "hold": "按住生效",
    "press": "按下触发",
}

# 常见变量名 → (类别, 功能说明)
# 类别：form=多形态循环  style=多档样式  toggle=开关（0/1）  trigger=触发一次
_VAR_MEANING: dict[str, tuple[str, str]] = {
    "swapvar": ("form", "切换形态"),
    "texvar": ("style", "切换贴图样式"),
    "alwaysonshader": ("toggle", "切换 Shader 常亮"),
    "mask": ("toggle", "切换面具"),
    "swappanty": ("toggle", "切换内衣款式"),
    "swappatch": ("toggle", "切换补丁细节"),
    "underwateroutfit": ("toggle", "切换潜水服装"),
    "underwateroutfitselect": ("style", "切换潜水服装样式"),
    "is_burst": ("trigger", "触发爆发 / 技能特效"),
    "burst": ("trigger", "触发爆发 / 技能特效"),
}

# 按键节里常见的副作用变量（不属于“按键功能”，展示时略过）
_SIDE_VARS = {"creditinfo", "press", "active"}

_ACTIVE_RE = re.compile(r"^\$[Aa]ctive(?:Character)?\s*==\s*1$")


def format_key(raw: str) -> str:
    """把 3DMigoto 的按键写法（VK_RIGHT / q / control VK_R）转成可读按键名。"""
    raw = (raw or "").strip()
    if not raw:
        return ""
    names: list[str] = []
    for tok in raw.split():
        low = tok.lower()
        if low in _KEY_LABELS:
            lab = _KEY_LABELS[low]
        elif tok.upper() in _KEY_LABELS:
            lab = _KEY_LABELS[tok.upper()]
        elif len(tok) == 1 and tok.isalpha():
            lab = tok.upper()
        else:
            lab = tok
        if lab:
            names.append(lab)
    return " + ".join(names)


def merged_parts(ini_text: str) -> list[str]:
    """读取合并 Mod 头部 `; Merged Mod: .\\A\\X.ini, .\\B\\X.ini` 的子目录名列表。"""
    m = _MERGED_RE.search(ini_text or "")
    if not m:
        return []
    parts: list[str] = []
    for raw in m.group(1).split(","):
        item = raw.strip()
        if not item:
            continue
        # 取 .ini 前的最后一级目录名
        item = item.replace("/", "\\")
        if "\\" in item:
            item = item.rsplit("\\", 1)[0] if item.lower().endswith(".ini") else item.rsplit("\\", 1)[-1]
            item = item.rsplit("\\", 1)[-1]
        elif item.lower().endswith(".ini"):
            item = item[:-4]
        item = item.strip()
        if not item:
            continue
        # 去掉 `1 - ` / `0. ` 之类的前缀序号
        clean = re.sub(r"^\d+\s*[-._]\s*", "", item).strip()
        parts.append(clean or item)
    return parts


def _var_meaning(name: str) -> tuple[str, str]:
    low = name.lower()
    if low in _VAR_MEANING:
        return _VAR_MEANING[low]
    if "shader" in low:
        return ("toggle", "切换 Shader")
    if "mask" in low:
        return ("toggle", "切换面具")
    if "tex" in low or "texture" in low:
        return ("style", "切换贴图样式")
    if "burst" in low:
        return ("trigger", "触发爆发 / 技能特效")
    if "panty" in low:
        return ("toggle", "切换内衣款式")
    if "patch" in low:
        return ("toggle", "切换补丁细节")
    if "swap" in low:
        return ("form", "切换外观")
    return ("style", f"切换 ${name}")


def _split_values(raw: str) -> list[str]:
    vals = [v.strip() for v in raw.split(",") if v.strip()]
    return vals or [raw.strip()]


def _value_labels(var_name: str, kind: str, values: list[str], parts: list[str]) -> list[str] | None:
    low = var_name.lower()
    if low == "swapvar" and parts and len(parts) >= len(values) and len(values) > 1:
        return parts[: len(values)]
    if kind == "toggle" and len(values) > 1 and set(values) <= {"0", "1"}:
        return ["开" if v == "1" else "关" for v in values]
    return None


def _build_text(desc: str, kind: str, values: list[str], labels: list[str] | None) -> str:
    if kind == "trigger" or len(values) == 1:
        return desc
    if labels:
        return desc + "：" + " → ".join(labels)
    try:
        nums = [int(v) for v in values]
    except ValueError:
        nums = []
    if nums and nums == list(range(nums[0], nums[0] + len(nums))):
        return f"{desc}：共 {len(nums)} 档（{nums[0]}–{nums[-1]}，按键轮流切换）"
    return f"{desc}：可选 " + " / ".join(values)


def _condition_text(cond: str) -> str:
    """把常见条件翻成中文；只有“角色激活”这种通用条件时返回空串（不展示）。"""
    c = (cond or "").strip()
    if not c:
        return ""
    if _ACTIVE_RE.match(c):
        return ""
    t = c
    t = re.sub(r"\$[Aa]ctive(?:Character)?\s*==\s*1", "该角色出战时", t)
    t = re.sub(r"\$submerged\s*==\s*1", "潜水时", t)
    t = re.sub(r"\$submerged\s*==\s*0", "未潜水时", t)
    t = re.sub(r"\$underwaterOutfit\s*==\s*1", "潜水服装", t)
    t = re.sub(r"\$underwaterOutfit\s*==\s*0", "陆地服装", t)
    t = re.sub(r"time\s*-\s*\$burst_start_time\s*>\s*\$burst_cooldown", "爆发冷却结束后", t)
    t = t.replace("&&", " 且 ").replace("||", " 或 ")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def parse_ini(text: str, source: str = "merged.ini") -> list[dict]:
    """解析一段 INI 文本里的所有 [Key...] 节，返回按键条目列表。"""
    parts = merged_parts(text or "")
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for m in _SECTION_RE.finditer(text or ""):
        sec = m.group(1).strip()
        if not sec.lower().startswith("key"):
            continue
        body = m.group(2)
        kv: dict[str, str] = {}
        assigns: list[tuple[str, list[str]]] = []
        for raw_line in body.splitlines():
            line = raw_line.split(";", 1)[0].strip()
            if not line or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if not k or not v:
                continue
            if k.startswith("$"):
                assigns.append((k[1:], _split_values(v)))
            else:
                kv[k.lower()] = v
        key_raw = kv.get("key", "")
        if not key_raw:
            continue
        key_txt = format_key(key_raw)
        back_txt = format_key(kv.get("back", ""))
        key_text = f"{key_txt} / {back_txt}" if back_txt and back_txt != key_txt else key_txt
        dedupe = (sec.lower(), key_text)
        if dedupe in seen:
            continue
        seen.add(dedupe)
        cands = [(n, vals) for n, vals in assigns if n.lower() not in _SIDE_VARS]
        if not cands:
            cands = assigns
        if not cands:
            continue
        primary = next((c for c in cands if len(c[1]) > 1), cands[0])
        var_name, values = primary
        kind, desc = _var_meaning(var_name)
        labels = _value_labels(var_name, kind, values, parts)
        text_line = _build_text(desc, kind, values, labels)
        typ = (kv.get("type") or "").lower()
        cond = kv.get("condition", "")
        targets = []
        for n, vals in cands:
            k2, _ = _var_meaning(n)
            targets.append({
                "var": "$" + n,
                "values": vals,
                "labels": _value_labels(n, k2, vals, parts),
            })
        out.append({
            "section": sec,
            "key": key_txt,
            "back": back_txt,
            "key_text": key_text,
            "type": typ,
            "type_text": _TYPE_LABELS.get(typ, typ),
            "var": "$" + var_name,
            "values": values,
            "labels": labels,
            "kind": kind,
            "desc": desc,
            "text": text_line,
            "condition": cond,
            "condition_text": _condition_text(cond),
            "targets": targets,
            "source": source,
        })
    return out


def variant_root_ini(variant_dir: Path) -> Path | None:
    """多版本包某个版本目录根上的 INI（merged.ini 或 DISABLED_merged.ini），不深入子目录。"""
    try:
        inis = sorted(p for p in Path(variant_dir).iterdir() if p.is_file() and p.suffix.lower() == ".ini")
    except Exception:
        return None
    if not inis:
        return None
    active = [p for p in inis if not p.name.upper().startswith("DISABLED")]
    return (active or inis)[0]


def parse_ini_file(path: Path) -> list[dict]:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []
    return parse_ini(text, source=Path(path).name)


def scan_mod(mod_root: Path) -> list[dict]:
    """扫描一个 Mod 当前启用 INI 里的所有 [Key...] 按键。"""
    try:
        from . import scanner
        inis = scanner.iter_active_inis(Path(mod_root))
    except Exception:
        inis = []
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for ini in inis:
        for e in parse_ini_file(ini):
            k = (e["section"].lower(), e["key_text"])
            if k in seen:
                continue
            seen.add(k)
            entries.append(e)
    return entries


def variant_keys(variant_dir: Path) -> list[dict]:
    """多版本包某个版本（无论启用还是禁用）根 INI 里的按键。"""
    ini = variant_root_ini(variant_dir)
    return parse_ini_file(ini) if ini else []


def summary(entries: list[dict]) -> str:
    """一行按键摘要，如 `→ / ← 切换形态 · 5 切换 Shader 常亮`。"""
    parts: list[str] = []
    for e in entries:
        s = f"{e['key_text']} {e['desc']}"
        if s not in parts:
            parts.append(s)
    return " · ".join(parts)


def variant_summary(variant_dir: Path) -> str:
    return summary(variant_keys(variant_dir))
