"""hashfix.py — 旧 Mod 哈希修复（4.1 / 4.3 / 4.4-4.7 / 5.4 / 7.2），基于内置 GIFix 映射表。

- 只读 `vendor/gifix/GIFixVersion72.py`（import 取表与纯函数，不改 vendor）。
- `plan()` 只读快速；`apply()` 改文件前一律备份到 backup_dir，并保证幂等。
- 4.1 顶点组重映射（remaps 表命中）按 GIFix 的 32 字节 blend 顶点组格式重映射 Mod 内
  `*blend*.buf`（含多版本/合并包的子目录）；触发条件与 GIFix 一致：INI 里出现 4.4 时代的
  remap 键（如 6d197625），或能在 4.1→4.4 映射里变成该键的 4.1 旧哈希（如 e4fc5902）。
  7.2 时代原生 Mod（只有 7.2 新哈希）不触发，避免把新顶点组再映射一次。
- 全程不抛异常到调用方：失败转成 warn/error Action。
"""
from __future__ import annotations

import importlib.util
import json
import re
import struct
import threading
from pathlib import Path
from typing import Any

from . import config, fsutil, scanner
from .models import Action

VERSION_ORDER = ["4.1", "4.3", "4.4-4.7", "5.4", "7.2"]
STATE_FILE = ".modmaster_state.json"

_lock = threading.Lock()
_cache: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# 映射表加载
# ---------------------------------------------------------------------------
def _flatten_grouped(table: dict) -> dict[str, str]:
    """{'Characters': {'Odette': {'old':'new'}}} → {'old':'new'}（小写）。"""
    out: dict[str, str] = {}
    for cat in table.values():
        if not isinstance(cat, dict):
            continue
        for _char, hashes in cat.items():
            if not isinstance(hashes, dict):
                continue
            for old, new in hashes.items():
                if old and new and old != new:
                    out[old.lower()] = new.lower()
    return out


def load_maps() -> dict[str, Any]:
    """加载 GIFix 映射表（带缓存）。失败抛 RuntimeError，由 plan/apply 兜底。"""
    global _cache
    if _cache is not None:
        return _cache
    with _lock:
        if _cache is not None:
            return _cache
        script = config.GIFIX_SCRIPT
        if not script.is_file():
            raise RuntimeError(f"缺少内置哈希映射表：{script}")
        spec = importlib.util.spec_from_file_location("_modmaster_gifix72", str(script))
        if spec is None or spec.loader is None:
            raise RuntimeError("无法加载 GIFix 映射表")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # 该脚本仅定义表/函数，无副作用
        maps: dict[str, dict[str, str]] = {
            "4.1": {k.lower(): v.lower() for k, v in getattr(mod, "oldvsnew_41", {}).items() if v},
            "4.3": {k.lower(): v.lower() for k, v in getattr(mod, "oldvsnew_43", {}).items() if v},
            "4.4-4.7": {k.lower(): v.lower() for k, v in getattr(mod, "old_vs_new", {}).items() if v},
            "5.4": _flatten_grouped(getattr(mod, "old_vs_new_54", {})),
            "7.2": _flatten_grouped(getattr(mod, "old_vs_new_72", {})),
        }
        remaps: dict[str, dict[str, Any]] = {}
        for key, rd in getattr(mod, "remaps", {}).items():
            try:
                remaps[key.lower()] = {"name": getattr(rd, "name", str(key)), "mapping": list(rd.mapping)}
            except Exception:
                continue
        # 触发集：remap 键本身 + 4.1→4.4 映射后变成该键的 4.1 旧哈希。
        # （GIFix 在 4.1 修复步骤之后按 remap 键触发重映射；不把 7.2 新哈希算进来，
        #  否则 7.2 时代原生 Mod 会被二次重映射而损坏顶点组。）
        for rkey in list(remaps):
            trig = {rkey}
            for old, new in maps["4.1"].items():
                if new == rkey:
                    trig.add(old)
            remaps[rkey]["triggers"] = trig
        new72 = set(maps["7.2"].values())
        _cache = {"maps": maps, "remaps": remaps, "new72": new72}
        return _cache


# ---------------------------------------------------------------------------
# 文本扫描工具
# ---------------------------------------------------------------------------
def _token_re(hex8: str) -> re.Pattern:
    return re.compile(r"(?<![0-9a-fA-F])" + re.escape(hex8) + r"(?![0-9a-fA-F])", re.I)


_HEX8_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{8}(?![0-9a-fA-F])")


def _scan_text(text: str, maps: dict[str, dict[str, str]]) -> list[dict]:
    """检测文本中各版本旧哈希命中。返回 [{version, old, new, count}]（按 VERSION_ORDER）。"""
    hits: list[dict] = []
    tokens = {m.group(0).lower() for m in _HEX8_RE.finditer(text)}
    if not tokens:
        return hits
    for ver in VERSION_ORDER:
        mp = maps.get(ver) or {}
        for tok in sorted(tokens):
            new = mp.get(tok)
            if new:
                cnt = len(_token_re(tok).findall(text))
                if cnt:
                    hits.append({"version": ver, "old": tok, "new": new.lower(), "count": cnt})
    return hits


def _remap_hits(text: str, remaps: dict[str, dict[str, Any]]) -> list[str]:
    """返回命中的 remap 键（按 remaps 顺序）。命中的可能是键本身或其 4.1 旧哈希。"""
    tokens = {m.group(0).lower() for m in _HEX8_RE.finditer(text)}
    out: list[str] = []
    for key, info in remaps.items():
        trig = info.get("triggers") or {key}
        if tokens & trig:
            out.append(key)
    return out


def _remap_hit_tokens(text: str, remaps: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """命中键 → 实际出现的触发哈希（用于报告说明）。"""
    tokens = {m.group(0).lower() for m in _HEX8_RE.finditer(text)}
    out: dict[str, list[str]] = {}
    for key in _remap_hits(text, remaps):
        trig = remaps[key].get("triggers") or {key}
        out[key] = sorted(tokens & trig)
    return out


def _mod_blends(mod_root: Path) -> list[Path]:
    """Mod 目录内 GIFix 认可的 blend 顶点缓冲（递归，含多版本/合并包的子目录）：
    文件名含 blend 且以 .buf 结尾，跳过 .bak 备份。"""
    out: list[Path] = []
    try:
        for p in sorted(mod_root.rglob("*.buf"), key=lambda x: str(x).lower()):
            try:
                if not p.is_file():
                    continue
            except OSError:
                continue
            low = p.name.lower()
            if "blend" in low and low.endswith(".buf") and not low.endswith(".bak"):
                out.append(p)
    except OSError:
        pass
    return out


def _remap_blend(data: bytes, mapping: list[int]) -> bytes | None:
    """按 GIFix 规则重映射 32 字节 stride 的 blend 顶点组索引；无变化返回 None。"""
    stride = 32
    if not data or len(data) % stride != 0:
        return None
    buf = bytearray(data)
    changed = False
    for off in range(0, len(data), stride):
        for x in range(4):
            weight = struct.unpack_from("<f", data, off + x * 4)[0]
            index = struct.unpack_from("<I", data, off + 16 + x * 4)[0]
            if weight != 0 and index < len(mapping):
                new_index = mapping[index]
                if new_index != index:
                    struct.pack_into("<I", buf, off + 16 + x * 4, new_index)
                    changed = True
    return bytes(buf) if changed else None


# ---------------------------------------------------------------------------
# 状态（幂等标记：记录已重映射过的 blend 文件）
# ---------------------------------------------------------------------------
def _read_state(mod_root: Path) -> dict:
    p = mod_root / STATE_FILE
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(mod_root: Path, state: dict) -> None:
    p = mod_root / STATE_FILE
    try:
        p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 供 UI / 报告使用的哈希状态概览
# ---------------------------------------------------------------------------
def inspect_hashes(mod_root: Path | str) -> dict:
    """只读统计：旧哈希命中、7.2 新哈希命中、未知哈希数量。"""
    mod_root = Path(mod_root)
    out: dict[str, Any] = {
        "old_hits": [], "old_count": 0, "new72_count": 0,
        "unknown": [], "hash_count": 0, "error": "",
    }
    try:
        data = load_maps()
    except Exception as exc:
        out["error"] = str(exc)
        return out
    maps, new72 = data["maps"], data["new72"]
    known_new: set[str] = set()
    for mp in maps.values():
        known_new.update(mp.values())
    unknown: set[str] = set()
    total = 0
    try:
        inis = scanner.iter_active_inis(mod_root)
    except Exception as exc:
        out["error"] = str(exc)
        return out
    for ini in inis:
        try:
            text = fsutil.read_text(ini)
        except Exception:
            continue
        hits = _scan_text(text, maps)
        if hits:
            out["old_hits"].extend({"file": fsutil.rel_to(ini, mod_root), **h} for h in hits)
            out["old_count"] += sum(h["count"] for h in hits)
        tokens = {m.group(0).lower() for m in _HEX8_RE.finditer(text)}
        total += len(tokens)
        for tok in tokens:
            if tok in new72:
                out["new72_count"] += 1
            elif tok not in known_new and not any(tok in mp for mp in maps.values()):
                unknown.add(tok)
    out["hash_count"] = total
    out["unknown"] = sorted(unknown)
    return out


# ---------------------------------------------------------------------------
# plan（只读）
# ---------------------------------------------------------------------------
def plan(mod_root: Path | str) -> list[Action]:
    mod_root = Path(mod_root)
    actions: list[Action] = []
    try:
        data = load_maps()
    except Exception as exc:
        return [Action(kind="hash", rule="HASH-ERR", title="哈希映射表加载失败",
                       detail=f"{type(exc).__name__}: {exc}", severity="warn", error=str(exc))]
    maps, remaps = data["maps"], data["remaps"]
    try:
        inis = scanner.iter_active_inis(mod_root)
    except Exception as exc:
        return [Action(kind="hash", rule="HASH-ERR", title="扫描活动 INI 失败",
                       detail=str(exc), severity="warn", error=str(exc))]
    for ini in inis:
        try:
            text = fsutil.read_text(ini)
        except Exception as exc:
            actions.append(Action(kind="hash", rule="HASH-ERR", title=f"读取失败：{ini.name}",
                                  detail=str(exc), files=[fsutil.rel_to(ini, mod_root)],
                                  severity="warn", error=str(exc)))
            continue
        rel = fsutil.rel_to(ini, mod_root)
        hits = _scan_text(text, maps)
        by_ver: dict[str, list[dict]] = {}
        for h in hits:
            by_ver.setdefault(h["version"], []).append(h)
        for ver in VERSION_ORDER:
            hs = by_ver.get(ver)
            if not hs:
                continue
            n = sum(h["count"] for h in hs)
            detail = "；".join(f"{h['old']}→{h['new']}" + (f" ×{h['count']}" if h["count"] > 1 else "") for h in hs)
            actions.append(Action(
                kind="hash", rule=f"HASH-{ver}",
                title=f"旧哈希 → 7.2：{len(hs)} 组 / {n} 处（{ver} 映射）",
                detail=detail, files=[rel], severity="fix",
            ))
        # 4.1 顶点组重映射
        rhits = _remap_hits(text, remaps)
        hit_tokens = _remap_hit_tokens(text, remaps)
        for key in rhits:
            info = remaps[key]
            blends = _mod_blends(mod_root)
            brels = [fsutil.rel_to(b, mod_root) for b in blends]
            tok_txt = "、".join(hit_tokens.get(key) or [key])
            if not blends:
                actions.append(Action(
                    kind="hash", rule="HASH-4.1-REMAP",
                    title=f"4.1 顶点组重映射（{info['name']}）缺少 blend .buf",
                    detail=f"命中 {tok_txt}，但 Mod 目录里没有 *blend*.buf 文件，无法重映射顶点组；请检查 mod 是否完整（缺 Blend 文件会导致人物撕裂）。",
                    files=[rel], severity="warn",
                ))
            else:
                actions.append(Action(
                    kind="hash", rule="HASH-4.1-REMAP",
                    title=f"4.1 顶点组重映射（{info['name']}）：{len(blends)} 个 blend 文件",
                    detail=f"命中 {tok_txt}；将重映射 blend .buf：{', '.join(brels)}。"
                           + ("（已有重映射记录，将跳过）" if _already_remapped(mod_root, brels, info["name"]) else ""),
                    files=[rel] + brels, severity="fix",
                ))
    return actions


def _already_remapped(mod_root: Path, brels: list[str], name: str) -> bool:
    state = _read_state(mod_root)
    done = state.get("remaps", {})
    return bool(brels) and all(name in (done.get(r) or []) for r in brels)


# ---------------------------------------------------------------------------
# apply（就地修复 + 备份 + 幂等）
# ---------------------------------------------------------------------------
def apply(mod_root: Path | str, backup_dir: Path | str) -> list[Action]:
    mod_root = Path(mod_root)
    backup_dir = Path(backup_dir)
    actions: list[Action] = []
    try:
        data = load_maps()
    except Exception as exc:
        return [Action(kind="hash", rule="HASH-ERR", title="哈希映射表加载失败",
                       detail=f"{type(exc).__name__}: {exc}", severity="warn", error=str(exc))]
    maps, remaps = data["maps"], data["remaps"]
    try:
        inis = scanner.iter_active_inis(mod_root)
    except Exception as exc:
        return [Action(kind="hash", rule="HASH-ERR", title="扫描活动 INI 失败",
                       detail=str(exc), severity="warn", error=str(exc))]
    state = _read_state(mod_root)
    state_remaps: dict[str, list[str]] = state.get("remaps") or {}
    state_dirty = False

    # 预计算：哪些文件要改、改什么
    ini_plans: list[dict] = []
    all_backup_rels: list[str] = []
    for ini in inis:
        rel = fsutil.rel_to(ini, mod_root)
        try:
            text = fsutil.read_text(ini)
        except Exception as exc:
            actions.append(Action(kind="hash", rule="HASH-ERR", title=f"读取失败：{ini.name}",
                                  detail=str(exc), files=[rel], severity="warn", error=str(exc)))
            continue
        hits = _scan_text(text, maps)
        by_ver: dict[str, list[dict]] = {}
        for h in hits:
            by_ver.setdefault(h["version"], []).append(h)
        new_text = text
        applied_groups: list[tuple[str, list[dict]]] = []
        for ver in VERSION_ORDER:
            hs = by_ver.get(ver)
            if not hs:
                continue
            for h in hs:
                new_text, _n = _token_re(h["old"]).subn(h["new"], new_text)
            applied_groups.append((ver, hs))
        remap_jobs: list[dict] = []
        for key in _remap_hits(text, remaps):
            info = remaps[key]
            blends = _mod_blends(mod_root)
            if not blends:
                actions.append(Action(
                    kind="hash", rule="HASH-4.1-REMAP",
                    title=f"4.1 顶点组重映射（{info['name']}）缺少 blend .buf",
                    detail=f"命中 {key}，但 Mod 目录里没有 *blend*.buf 文件，跳过。", files=[rel],
                    severity="warn",
                ))
                continue
            remap_jobs.append({"key": key, "name": info["name"], "mapping": info["mapping"],
                               "blends": blends, "ini_rel": rel})
        if applied_groups or remap_jobs:
            ini_plans.append({"ini": ini, "rel": rel, "text": text, "new_text": new_text,
                              "groups": applied_groups, "remaps": remap_jobs})
            if new_text != text:
                all_backup_rels.append(rel)
            for job in remap_jobs:
                for b in job["blends"]:
                    brel = fsutil.rel_to(b, mod_root)
                    if job["name"] not in (state_remaps.get(brel) or []):
                        all_backup_rels.append(brel)

    if all_backup_rels:
        try:
            fsutil.backup_files(mod_root, backup_dir, all_backup_rels)
        except Exception as exc:
            return [Action(kind="hash", rule="HASH-ERR", title="哈希修复备份失败，已中止",
                           detail=str(exc), severity="warn", error=str(exc))]

    # 落盘
    for ip in ini_plans:
        ini, rel = ip["ini"], ip["rel"]
        if ip["new_text"] != ip["text"]:
            try:
                fsutil.write_text(ini, ip["new_text"])
            except Exception as exc:
                actions.append(Action(kind="hash", rule="HASH-WRITE", title=f"写入失败：{ini.name}",
                                      detail=str(exc), files=[rel], severity="warn", error=str(exc)))
                continue
        for ver, hs in ip["groups"]:
            n = sum(h["count"] for h in hs)
            detail = "；".join(f"{h['old']}→{h['new']}" + (f" ×{h['count']}" if h["count"] > 1 else "") for h in hs)
            actions.append(Action(
                kind="hash", rule=f"HASH-{ver}",
                title=f"已修复旧哈希：{len(hs)} 组 / {n} 处（{ver} → 7.2 兼容）",
                detail=detail, files=[rel], severity="fix", applied=True,
            ))
        for job in ip["remaps"]:
            name = job["name"]
            changed: list[str] = []
            skipped: list[str] = []
            errors: list[str] = []
            brels_all: list[str] = []
            for b in job["blends"]:
                brel = fsutil.rel_to(b, mod_root)
                brels_all.append(brel)
                if name in (state_remaps.get(brel) or []):
                    skipped.append(brel)
                    continue
                try:
                    raw = b.read_bytes()
                    new_raw = _remap_blend(raw, job["mapping"])
                except Exception as exc:
                    errors.append(f"{brel}: {exc}")
                    continue
                if new_raw is None:
                    # 已重映射过或无需改动：仅记录标记，不写文件
                    state_remaps.setdefault(brel, [])
                    if name not in state_remaps[brel]:
                        state_remaps[brel].append(name)
                    state_dirty = True
                    skipped.append(brel)
                    continue
                try:
                    b.write_bytes(new_raw)
                except Exception as exc:
                    errors.append(f"{brel}: {exc}")
                    continue
                state_remaps.setdefault(brel, [])
                if name not in state_remaps[brel]:
                    state_remaps[brel].append(name)
                state_dirty = True
                changed.append(brel)
            if changed:
                actions.append(Action(
                    kind="hash", rule="HASH-4.1-REMAP",
                    title=f"已重映射 4.1 顶点组（{name}）：{len(changed)} 个 blend 文件",
                    detail=(f"已重映射：{', '.join(changed)}" +
                            (f"；跳过（已处理）：{len(skipped)}" if skipped else "") +
                            (f"；失败：{'; '.join(errors)}" if errors else "")),
                    files=[ip["rel"]] + brels_all, severity="fix", applied=True,
                    error="; ".join(errors),
                ))
            elif errors:
                actions.append(Action(
                    kind="hash", rule="HASH-4.1-REMAP",
                    title=f"4.1 顶点组重映射失败（{name}）",
                    detail="；".join(errors), files=[ip["rel"]] + brels_all,
                    severity="warn", error="；".join(errors),
                ))

    if state_dirty:
        state["remaps"] = state_remaps
        _write_state(mod_root, state)
    return actions
