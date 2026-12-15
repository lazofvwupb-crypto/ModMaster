"""Mod 生效检测：解析 3DMigoto 日志，判断已安装 Mod 是否真的被游戏加载。

原理（对照 `D:\\GenshinPS\\GIMI\\d3d11_log.txt` 的真实格式）：
- 日志按 `D3D11 DLL starting init - v x - <时间>` 分行，一次游戏启动 = 一个会话，取最后一个会话；
- ASCII 目录名的 Mod：日志会输出干净的 `Processing "D:\\...\\Mods\\<Mod>\\<ini>"` 行；
- 非 ASCII 目录名会被 3DMigoto 的日志转码破坏，`Processing` 行丢失，但 `[Resource\\Mods\\<标签>\\<INI相对路径>\\...]`
  命名空间仍保留（不可打印字符一一映射成 `?`，长度不变），用「活动 INI 相对路径」前缀精确归属，避免
  `刻情` 与 `可莉` 都映射成 `??` 的歧义；
- 若 Mod 的 INI 在上次游戏启动之后被改动过（刚修复/刚导入），日志无法反映最新状态 → 提示需重启游戏验证。
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from . import chars, config, scanner

_SESSION_RE = re.compile(r"^D3D11 DLL starting init - v ([\d.]+) - (.+)$")
_INIT_DATE = "%a %b %d %H:%M:%S %Y"
_CLEAN_PROC_RE = re.compile(r'^\s*Processing "([^"]+)"')

STATUS_TEXT = {
    "effective": "✅ 生效",
    "not_loaded": "❌ 未生效（未加载）",
    "inactive": "⏸ 已禁用",
    "stale": "⏳ 需重启游戏验证",
    "unclear": "❓ 无法确认",
    "no_log": "— 无日志",
}


def log_path() -> Path:
    return config.GIMI_DIR / "d3d11_log.txt"


def mangle_label(name: str) -> str:
    """3DMigoto 资源命名空间里对非 ASCII 字符的映射：每字符 → `?`，ASCII 原样保留。"""
    return "".join(ch if ord(ch) < 128 else "?" for ch in name)


def _parse_log(path: Path) -> dict | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    lines = text.splitlines()
    starts = [i for i, l in enumerate(lines) if "D3D11 DLL starting init" in l]
    if not starts:
        starts = [0]
    sessions: list[dict] = []
    for a, b in zip(starts, starts[1:] + [len(lines)]):
        seg = lines[a:b]
        start_dt = None
        if seg:
            m = _SESSION_RE.match(seg[0].strip())
            if m:
                try:
                    start_dt = datetime.strptime(m.group(2).strip(), _INIT_DATE)
                except ValueError:
                    start_dt = None
        sessions.append({
            "lines": seg,
            "start": start_dt,
            "text": "\n".join(seg),
            "low": "\n".join(seg).lower(),
        })
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return {"path": str(path), "mtime": mtime, "sessions": sessions}


def _active_ini_info(mod_dir: Path) -> list[dict]:
    out: list[dict] = []
    for ini in scanner.iter_active_inis(mod_dir):
        try:
            rel = ini.relative_to(mod_dir).as_posix().replace("/", "\\")
            mtime = ini.stat().st_mtime
        except (ValueError, OSError):
            continue
        out.append({"path": ini, "rel": rel, "mtime": mtime})
    return out


def _norm_win(p: str) -> str:
    return str(p).replace("/", "\\").lower()


def check_effective(mods_dir: Path | str | None = None, log: Path | str | None = None) -> dict:
    """检测所有已安装 Mod 是否生效。

    返回：{log, log_ok, session{start,lines}, mods[{name,path,char,active_inis,status,status_text,
    reasons,loaded_inis,loaded_inis_total,stale}], summary{...}}
    """
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    lp = Path(log) if log else log_path()
    parsed = _parse_log(lp) if lp.is_file() else None
    session = parsed["sessions"][-1] if parsed and parsed["sessions"] else None
    session_start = session.get("start") if session else None
    session_text = session["low"] if session else ""
    session_lines = session["lines"] if session else []

    mod_dirs = scanner.list_mod_dirs(md)
    # 先做两遍：先收集每个 Mod 的活动 INI 信息，用于识别日志标签歧义
    infos: list[dict] = []
    for p in mod_dirs:
        infos.append({"name": p.name, "path": str(p), "dir": p, "inis": _active_ini_info(p)})
    label_rel_count: dict[tuple[str, str], int] = {}
    for info in infos:
        if not info["inis"]:
            continue
        label = mangle_label(info["name"]).lower()
        for ini in info["inis"]:
            key = (label, ini["rel"].lower())
            label_rel_count[key] = label_rel_count.get(key, 0) + 1

    mods: list[dict] = []
    for info in infos:
        p: Path = info["dir"]
        name = info["name"]
        ch = chars.identify([name], p)
        char_txt = chars.char_label(ch)
        st = scanner.quick_stats(p)
        inis = info["inis"]
        entry: dict = {
            "name": name,
            "path": str(p),
            "char": char_txt,
            "char_id": ch.get("char_id"),
            "active_inis": st["active_inis"],
            "size_text": st["size_text"],
            "enabled": st["active_inis"] > 0,
            "loaded_inis": [],
            "loaded_inis_total": 0,
            "stale": False,
            "status": "",
            "status_text": "",
            "reasons": [],
        }
        if not session:
            entry["status"] = "no_log"
            entry["status_text"] = STATUS_TEXT["no_log"]
            entry["reasons"] = ["未找到游戏日志 d3d11_log.txt（需首次进游戏后才会生成）"]
            mods.append(entry)
            continue
        if not inis:
            entry["status"] = "inactive"
            entry["status_text"] = STATUS_TEXT["inactive"]
            entry["reasons"] = ["全部 INI 已禁用（或目录中没有活动 INI），3DMigoto 不会加载"]
            mods.append(entry)
            continue
        label = mangle_label(name)
        mod_dir_norm = _norm_win(p)
        # 1) 干净 Processing 行（仅 ASCII 目录名会出现）
        clean_loaded: list[str] = []
        for l in session_lines:
            m = _CLEAN_PROC_RE.match(l)
            if not m:
                continue
            proc = _norm_win(m.group(1))
            if proc.startswith(mod_dir_norm + "\\"):
                clean_loaded.append(m.group(1))
        # 2) 资源命名空间前缀（对非 ASCII 目录名同样有效）
        res_counts: dict[str, int] = {}
        ambiguous = False
        for ini in inis:
            key = (label.lower(), ini["rel"].lower())
            if label_rel_count.get(key, 0) > 1:
                ambiguous = True
            prefix = f"\\mods\\{label}\\{ini['rel']}\\".lower()
            n = session_text.count(prefix)
            if n:
                res_counts[ini["rel"]] = n
        # 3) 新旧判断：Mod 活动 INI 是否在上次游戏启动后被改动
        newest = max((i["mtime"] for i in inis), default=0.0)
        stale = bool(session_start is not None and newest > session_start.timestamp())
        entry["stale"] = stale
        res_total = sum(res_counts.values())
        loaded = bool(clean_loaded) or res_total > 0
        if loaded:
            entry["status"] = "effective"
            entry["status_text"] = STATUS_TEXT["effective"]
            if clean_loaded:
                entry["loaded_inis"] = [x.split("\\Mods\\")[-1] if "\\Mods\\" in x else x for x in clean_loaded]
            else:
                entry["loaded_inis"] = sorted(res_counts.keys())
            entry["loaded_inis_total"] = len(entry["loaded_inis"])
            entry["reasons"] = [
                f"日志中已加载 {entry['loaded_inis_total']}/{len(inis)} 个活动 INI",
            ]
            if clean_loaded:
                entry["reasons"].append("证据：Processing 路径命中")
            else:
                entry["reasons"].append("证据：资源命名空间命中（目录名含非 ASCII，日志按标签归属）")
            if stale:
                entry["reasons"].append("注意：该 Mod 在上次游戏启动后有改动，当前结果可能不是最新状态，建议重启游戏再验一次")
        elif stale:
            entry["status"] = "stale"
            entry["status_text"] = STATUS_TEXT["stale"]
            entry["reasons"] = ["上次游戏启动日志中没有该 Mod 的加载记录；但 Mod 在启动后被改动过（刚修复/刚导入），请重启游戏后再检测"]
        elif ambiguous:
            entry["status"] = "unclear"
            entry["status_text"] = STATUS_TEXT["unclear"]
            entry["reasons"] = ["日志中没有干净路径可区分（目录名含非 ASCII），且与其他 Mod 映射到同一日志标签，无法单独确认"]
        else:
            entry["status"] = "not_loaded"
            entry["status_text"] = STATUS_TEXT["not_loaded"]
            entry["reasons"] = [
                "日志中没有该 Mod 的加载记录",
                "可能原因：上次启动游戏时该 Mod 尚未启用 / 文件不完整被跳过 / 3DMigoto 未使用此 Mods 目录",
            ]
        mods.append(entry)

    mods.sort(key=lambda m: (m["status"] not in ("not_loaded", "unclear"), m["name"].lower()))
    by = {k: 0 for k in STATUS_TEXT}
    for m in mods:
        by[m["status"]] = by.get(m["status"], 0) + 1
    enabled_mods = [m for m in mods if m["enabled"]]
    effective_enabled = [m for m in enabled_mods if m["status"] == "effective"]
    bad = [m["name"] for m in enabled_mods if m["status"] not in ("effective",)]
    return {
        "log": str(lp),
        "log_ok": bool(session),
        "log_mtime": parsed["mtime"] if parsed else 0.0,
        "session": {
            "start": session_start.strftime("%Y-%m-%d %H:%M:%S") if session_start else "未知",
            "lines": len(session_lines) if session else 0,
            "sessions": len(parsed["sessions"]) if parsed else 0,
        } if session else None,
        "mods": mods,
        "summary": {
            "total": len(mods),
            "enabled": len(enabled_mods),
            "effective": by.get("effective", 0),
            "not_loaded": by.get("not_loaded", 0),
            "inactive": by.get("inactive", 0),
            "stale": by.get("stale", 0),
            "unclear": by.get("unclear", 0),
            "no_log": by.get("no_log", 0),
            "effective_enabled": len(effective_enabled),
            "problems": bad,
            "all_ok": bool(session) and len(enabled_mods) > 0 and len(effective_enabled) == len(enabled_mods),
        },
    }


def refresh_mod_effective(mod_name: str, mods_dir: Path | str | None = None) -> dict | None:
    """只检测单个 Mod（用于导入后/修复后即时提示）。"""
    res = check_effective(mods_dir)
    for m in res["mods"]:
        if m["name"] == mod_name:
            return m
    return None
