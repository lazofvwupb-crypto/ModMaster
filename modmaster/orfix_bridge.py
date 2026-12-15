"""ORFix 材质/着色器修复桥接 + 平法线兜底。

设计目标（与 pipeline / UI 约定）：
- plan(mod_root)         只读：调用内置 ORFix `preview`，把可自动修复的候选转成 Action；
                         同时检查「缺少法线贴图」的材质并给出平法线方案。
- apply(mod_root, backup_dir)  先备份将被改的 INI，再调用 ORFix `normal` 实际修复，
                         并把 ORFix 写入的修复转成 applied=True 的 Action；随后生成平法线 DDS。
- rollback(mod_root)     可选兜底：调用 ORFix `rollback` 恢复其 manifest 记录的 INI。
                         （pipeline 的回滚还会用 backup_dir 还原 + 删除新建文件）

约束：
- 只读预览不改任何 mod 文件；正常修复失败不抛异常，只升级为 warn Action；
- 过滤 ORFix 的固定环境告警（全局库、指纹库版本），只暴露真实 errors；
- 所有新生成文件都在 mod 根目录内，不写系统配置、不联网。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from . import fsutil, inifile, scanner
from .models import Action

_KIND = "orfix"
_ORFIX_DIR = Path(__file__).resolve().parent.parent / "vendor" / "orfix"
_ORFIX_MAIN = _ORFIX_DIR / "main.py"
_PREVIEW_TIMEOUT = 180
_NORMAL_TIMEOUT = 300
_ROLLBACK_TIMEOUT = 180

# ORFix 的固定环境提示（单模扫描时是误报/噪声，不暴露给用户）
_NOISE_WARNINGS = ("全局库", "角色指纹库 revision", "数据库更新状态")

_RULE_CATEGORY = {
    "MAT": "材质绑定",
    "TEX": "贴图槽位",
    "FACE": "面部/表情",
    "SAFE": "安全策略",
    "HASH": "哈希保护",
}

_PS_T0_RE = re.compile(r"^(?:\$)?ps-t0\s*=\s*resource\s*([^\s]+)\s*$", re.IGNORECASE)
_RESOURCE_SECTION_RE = re.compile(r"^resource", re.IGNORECASE)


# ---------------------------------------------------------------------------
# 子进程调用
# ---------------------------------------------------------------------------
def _run_orfix(mod_root: Path, phase: str, timeout: int) -> dict:
    """运行 ORFix 子进程并解析 stdout JSON；失败抛 RuntimeError。"""
    if not _ORFIX_MAIN.is_file():
        raise RuntimeError(f"未找到内置 ORFix 引擎：{_ORFIX_MAIN}")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        proc = subprocess.run(
            [sys.executable, str(_ORFIX_MAIN), phase, str(mod_root)],
            cwd=str(_ORFIX_DIR), capture_output=True, env=env, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ORFix {phase} 超时（>{timeout}s）") from exc
    except OSError as exc:
        raise RuntimeError(f"无法启动 ORFix：{exc}") from exc
    out = (proc.stdout or b"").decode("utf-8", "replace")
    err = (proc.stderr or b"").decode("utf-8", "replace")
    if proc.returncode != 0 and not out.strip():
        raise RuntimeError(f"ORFix 退出码 {proc.returncode}：{err.strip()[-400:] or '无输出'}")
    try:
        data = _extract_json(out)
    except Exception as exc:
        tail = (out.strip() or err.strip())[-400:]
        raise RuntimeError(f"ORFix 输出无法解析：{tail}") from exc
    data.setdefault("records", [])
    data.setdefault("errors", [])
    data.setdefault("warnings", [])
    data.setdefault("changes", [])
    data.setdefault("modified", 0)
    data.setdefault("scanned", 0)
    return data


def _extract_json(text: str) -> dict:
    s = text.strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    # ORFix 偶尔在 JSON 前打印提示行：从最后一个 '{' 起尝试解析
    pos = s.rfind("{")
    while pos != -1:
        try:
            obj = json.loads(s[pos:])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        pos = s.rfind("{", 0, pos)
    raise ValueError("no JSON object in ORFix output")


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _rel(mod_root: Path, raw_path: str | None, fallback_ini: str = "") -> str:
    """把 ORFix 记录里的绝对路径转成相对 mod 根目录的 / 分隔路径。"""
    if raw_path:
        try:
            p = Path(raw_path).resolve()
            return p.relative_to(mod_root.resolve()).as_posix()
        except Exception:
            return Path(raw_path).name
    return fallback_ini


def _clean_warnings(warnings: list) -> list[str]:
    out: list[str] = []
    for w in warnings or []:
        s = str(w)
        if any(n in s for n in _NOISE_WARNINGS):
            continue
        out.append(s)
    return out


def _rule_title(rule_id: str) -> str:
    cat = _RULE_CATEGORY.get(str(rule_id).split("-")[0].upper(), "材质/着色器")
    return cat


def _group_records(records: list[dict], decision: str) -> list[dict]:
    """按 (rule_id, file) 聚合记录。"""
    groups: dict[tuple[str, str], dict] = {}
    for r in records:
        if r.get("decision") != decision:
            continue
        key = (str(r.get("rule_id", "ORFIX")), str(r.get("file", "")))
        g = groups.get(key)
        if g is None:
            g = {"rule_id": key[0], "file": key[1], "items": []}
            groups[key] = g
        g["items"].append(r)
    return list(groups.values())


def _detail_from_items(items: list[dict], limit: int = 6) -> str:
    parts: list[str] = []
    for it in items[:limit]:
        sec = str(it.get("section", "") or "")
        reason = str(it.get("reason", "") or "")
        diff = it.get("diff") or []
        piece = f"{sec}: {reason}" if sec and reason else (reason or sec)
        if diff:
            # diff 可能是字符串/行列表；保留前几行
            if isinstance(diff, (list, tuple)):
                dlines = [str(x).strip() for x in diff if str(x).strip()][:4]
            else:
                dlines = [str(diff).strip()][:4]
            if dlines:
                piece = (piece + " | " if piece else "") + " / ".join(dlines)
        if piece:
            parts.append(piece[:240])
    if len(items) > limit:
        parts.append(f"…另有 {len(items) - limit} 项")
    return "；".join(parts)[:900]


def _fix_actions(data: dict, mod_root: Path, applied: bool) -> list[Action]:
    records = data.get("records") or []
    actions: list[Action] = []

    if applied:
        groups = _group_records(records, "auto_repair")
        groups = [g for g in groups if any(it.get("execution") == "written" for it in g["items"])]
    else:
        groups = _group_records(records, "auto_repair")

    for g in groups:
        rid = g["rule_id"]
        items = g["items"]
        rel = _rel(mod_root, g["file"])
        title = f"{rid} {_rule_title(rid)}自动修复：{len(items)} 个区块"
        if applied:
            title = f"已修复（{rid} {_rule_title(rid)}）：{len(items)} 个区块"
        actions.append(Action(
            kind=_KIND, rule=f"ORFIX-{rid}", title=title,
            detail=_detail_from_items(items), files=[rel],
            severity="fix", applied=applied,
        ))

    if not applied:
        # preview 有候选但记录未归类（兜底）
        changes = [c for c in (data.get("changes") or []) if str(c).startswith("候选")]
        if changes and not actions:
            files = []
            for c in changes:
                p = str(c).split("：", 1)[-1].strip()
                if p:
                    files.append(p.replace("\\", "/"))
            actions.append(Action(
                kind=_KIND, rule="ORFIX-PREVIEW",
                title=f"ORFix 预览发现 {len(changes)} 个可修复 INI",
                detail="；".join(str(c) for c in changes[:6])[:900],
                files=files, severity="fix",
            ))
    else:
        if int(data.get("modified") or 0) > 0 and not actions:
            files = []
            for c in (data.get("changes") or []):
                s = str(c)
                p = s.split("：", 1)[-1].strip() if "：" in s else s
                if p and not p.startswith("已修复"):
                    files.append(p.replace("\\", "/"))
            actions.append(Action(
                kind=_KIND, rule="ORFIX-APPLIED",
                title=f"ORFix 已修复 {data.get('modified')} 个 INI",
                detail="；".join(str(c) for c in (data.get("changes") or [])[:6])[:900],
                files=files, severity="fix", applied=True,
            ))
    return actions


def _error_actions(errors: list, limit: int = 5) -> list[Action]:
    actions: list[Action] = []
    seen: set[str] = set()
    for e in errors or []:
        s = str(e).strip()
        if not s or s in seen:
            continue
        seen.add(s)
        actions.append(Action(
            kind=_KIND, rule="ORFIX-ERR", title="ORFix 报告问题",
            detail=s[:500], severity="warn", error=s[:500],
        ))
        if len(actions) >= limit:
            break
    return actions


def _summary_info(data: dict, mod_root: Path) -> Action | None:
    """一条 info：说明 ORFix 预检整体情况（不改文件）。"""
    records = data.get("records") or []
    auto = sum(1 for r in records if r.get("decision") == "auto_repair")
    nd = sum(1 for r in records if r.get("decision") == "needs_diagnosis")
    blk = sum(1 for r in records if r.get("decision") == "blocked")
    scanned = int(data.get("scanned") or 0)
    title = (f"ORFix 材质/面部预检：扫描 {scanned} 个 INI，"
             f"{auto} 项可自动修复，{nd} 项待诊断，{blk} 项被安全策略拦截")
    reasons: list[str] = []
    for r in records:
        if r.get("decision") in ("needs_diagnosis", "blocked"):
            why = str(r.get("reason") or "").strip()
            tag = f"{r.get('rule_id', '')} {r.get('section', '')}".strip()
            if why:
                reasons.append(f"{tag}: {why}"[:160])
            if len(reasons) >= 4:
                break
    detail = "；".join(reasons)[:700]
    if nd or blk:
        detail = (detail + " | " if detail else "") + "「待诊断/被拦截」是 ORFix 的保守策略（角色身份或绘制路径未确认），不是故障；已由哈希/结构/INI 步骤兜底。"
    return Action(kind=_KIND, rule="ORFIX-INFO", title=title, detail=detail, severity="info")


# ---------------------------------------------------------------------------
# 平法线兜底（缺 NormalMap → 4×4 未压缩平法线 DDS）
# ---------------------------------------------------------------------------
def flat_normal_dds(size: int = 4) -> bytes:
    """最小合法未压缩 A8R8G8B8 DDS，像素为平坦切线空间法线 (128,128,255,255)。"""
    size = max(1, int(size))
    # DDS_HEADER
    flags = 0x00081007  # CAPS|HEIGHT|WIDTH|PIXELFORMAT|LINEARSIZE
    pitch = size * 4
    header = struct.pack(
        "<4sIIIIIII44s", b"DDS ", 124, flags, size, size, pitch, 0, 0, b"\x00" * 44,
    )
    # DDS_PIXELFORMAT (32 bytes) + caps
    pf = struct.pack(
        "<II4sIIIII", 32, 0x41, b"\x00\x00\x00\x00", 32,
        0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000,
    )
    caps = struct.pack("<IIIII", 0x1000, 0, 0, 0, 0)
    pixel = bytes((0x80, 0x80, 0xFF, 0xFF)) * (size * size)
    return header + pf + caps + pixel


def _looks_normal(filename: str) -> bool:
    low = filename.lower()
    return any(k in low for k in ("normal", "nrm", "normalmap", "bump", "法线"))


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def _scan_missing_normals(mod_root: Path) -> list[dict]:
    """扫描活动 INI 的 ps-t0 引用，找出「名字像法线」但文件缺失的资源。

    只处理法线资源，避免把 ps-t0 指向的漫反射/光照贴图误判为缺法线。
    """
    inis = scanner.iter_active_inis(mod_root)
    parsed: list[tuple[Path, "inifile.IniFile"]] = []
    resources: dict[str, tuple[str, Path]] = {}  # 资源名(去掉 Resource 前缀, lower) -> (filename, ini_path)
    for ini in inis:
        try:
            doc = inifile.read_ini(ini)
        except Exception:
            continue
        parsed.append((ini, doc))
        for sec in doc.sections:
            if not _RESOURCE_SECTION_RE.match(sec.name):
                continue
            fname = ""
            for ln in sec.body():
                kv = inifile.get_kv(ln)
                if kv and kv[0].lower() == "filename":
                    fname = kv[1].strip().strip('"')
                    break
            if fname:
                rkey = re.sub(r"^resource", "", sec.name, flags=re.IGNORECASE).strip().lower()
                resources[rkey] = (fname, ini)

    missing: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for ini, doc in parsed:
        for sec in doc.sections:
            if _RESOURCE_SECTION_RE.match(sec.name) or sec.name.lower().startswith(("commandlist", "staging")):
                continue
            for ln in sec.body():
                m = _PS_T0_RE.match(ln.strip())
                if not m:
                    continue
                res_value = m.group(1).strip().strip('"')
                rname = re.sub(r"^resource", "", res_value, flags=re.IGNORECASE).strip()
                key = (ini.as_posix(), rname.lower())
                if key in seen:
                    continue
                seen.add(key)
                res = resources.get(rname.lower())
                if res is not None:
                    fname, rini = res
                    if not (_looks_normal(rname) or _looks_normal(fname)):
                        continue
                    fname_norm = fname.replace("\\", "/")
                    base = rini.parent
                    target = (base / fname_norm)
                    if target.is_file() or (mod_root / fname_norm).is_file():
                        continue
                    target = (base / fname_norm).resolve()
                    if not _inside(target, mod_root):
                        missing.append({
                            "ini": ini, "rname": rname, "res_value": res_value, "section": sec.name,
                            "target": target, "create_section": False,
                            "safe": False, "filename": fname_norm,
                        })
                    else:
                        missing.append({
                            "ini": ini, "rname": rname, "res_value": res_value, "section": sec.name,
                            "target": target, "create_section": False,
                            "safe": True, "filename": fname_norm,
                        })
                else:
                    # 资源段缺失：只在 ps-t0 指向的名字明显是法线贴图时兜底
                    if not _looks_normal(rname):
                        continue
                    fname = f"{rname}.dds"
                    target = (ini.parent / fname).resolve()
                    if not _inside(target, mod_root):
                        missing.append({
                            "ini": ini, "rname": rname, "res_value": res_value, "section": sec.name,
                            "target": target, "create_section": True,
                            "safe": False, "filename": fname,
                        })
                    else:
                        missing.append({
                            "ini": ini, "rname": rname, "res_value": res_value, "section": sec.name,
                            "target": target, "create_section": True,
                            "safe": True, "filename": fname,
                        })
    return missing


def _flat_normal_plan(mod_root: Path) -> list[Action]:
    out: list[Action] = []
    try:
        missing = _scan_missing_normals(mod_root)
    except Exception:
        return out
    for m in missing:
        ini_rel = fsutil.rel_to(m["ini"], mod_root)
        try:
            target_rel = m["target"].resolve().relative_to(mod_root.resolve()).as_posix()
        except Exception:
            target_rel = str(m["target"])
        if not m["safe"]:
            out.append(Action(
                kind=_KIND, rule="ORFIX-FLATNORMAL",
                title=f"缺少法线贴图且路径越界：{m['filename']}",
                detail=f"{m['section']} 的 ps-t0 = Resource{m['rname']} 指向 mod 目录之外的路径，未自动生成平法线，请检查该 INI。",
                files=[ini_rel], severity="warn",
            ))
            continue
        extra = "（并补写缺失的 Resource 段）" if m["create_section"] else ""
        out.append(Action(
            kind=_KIND, rule="ORFIX-FLATNORMAL",
            title=f"缺少法线贴图 → 生成 4×4 平法线 DDS：{target_rel}",
            detail=(f"{m['section']} 的 ps-t0 = Resource{m['rname']} 引用的文件不存在"
                    f"（{m['filename']}）{extra}；缺法线会导致材质发绿/发黑，将自动生成最小合法平法线并写入该路径。"),
            files=[ini_rel, target_rel], severity="fix",
        ))
    return out


def _flat_normal_apply(mod_root: Path, backup_dir: Path) -> list[Action]:
    out: list[Action] = []
    try:
        missing = _scan_missing_normals(mod_root)
    except Exception:
        return out
    if not missing:
        return out
    # 先备份要改的 INI
    ini_rels = sorted({fsutil.rel_to(m["ini"], mod_root) for m in missing if m["safe"] and m["create_section"]})
    if ini_rels:
        try:
            fsutil.backup_files(mod_root, backup_dir, ini_rels)
        except Exception as exc:
            return [Action(kind=_KIND, rule="ORFIX-FLATNORMAL", title="平法线备份失败，已跳过",
                           detail=str(exc), severity="warn", error=str(exc))]
    dds = flat_normal_dds(4)
    appended: dict[str, set[str]] = {}
    for m in missing:
        ini_rel = fsutil.rel_to(m["ini"], mod_root)
        try:
            target_rel = m["target"].resolve().relative_to(mod_root.resolve()).as_posix()
        except Exception:
            target_rel = str(m["target"])
        if not m["safe"]:
            out.append(Action(
                kind=_KIND, rule="ORFIX-FLATNORMAL",
                title=f"缺少法线贴图且路径越界：{m['filename']}",
                detail=f"{m['section']} 的 ps-t0 = Resource{m['rname']} 指向 mod 目录之外的路径，未自动生成平法线，请检查该 INI。",
                files=[ini_rel], severity="warn",
            ))
            continue
        try:
            target: Path = m["target"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(dds)
        except Exception as exc:
            out.append(Action(
                kind=_KIND, rule="ORFIX-FLATNORMAL",
                title=f"平法线生成失败：{target_rel}",
                detail=f"{type(exc).__name__}: {exc}", files=[ini_rel], severity="warn", error=str(exc),
            ))
            continue
        if m["create_section"]:
            done = appended.setdefault(ini_rel, set())
            if m["rname"].lower() not in done:
                done.add(m["rname"].lower())
                try:
                    _append_resource_section(m["ini"], "Resource" + m["rname"], m["filename"])
                except Exception as exc:
                    out.append(Action(
                        kind=_KIND, rule="ORFIX-FLATNORMAL",
                        title=f"补写 Resource 段失败：{ini_rel}",
                        detail=f"{type(exc).__name__}: {exc}", files=[ini_rel], severity="warn", error=str(exc),
                    ))
        out.append(Action(
            kind=_KIND, rule="ORFIX-FLATNORMAL",
            title=f"已生成平法线：{target_rel}",
            detail=f"{m['section']} 的 ps-t0 缺失贴图已补 4×4 平法线 DDS，避免材质发绿。",
            files=[ini_rel, target_rel], severity="fix", applied=True,
        ))
    return out


def _append_resource_section(ini_path: Path, rname: str, filename: str) -> None:
    """在 INI 末尾追加 [<rname>] filename = <filename>。"""
    doc = inifile.read_ini(ini_path)
    raw = fsutil.read_text(ini_path)
    eol = "\r\n" if "\r\n" in raw else "\n"
    text = raw
    if text and not text.endswith(("\n", "\r")):
        text += eol
    text += f"{eol}[{rname}]{eol}filename = {filename}{eol}"
    fsutil.write_text(ini_path, text, doc.encoding)


# ---------------------------------------------------------------------------
# 公共 API
# ---------------------------------------------------------------------------
def plan(mod_root: Path | str) -> list[Action]:
    """只读预检：ORFix preview 候选 + 缺法线平法线方案。"""
    mod_root = Path(mod_root)
    actions: list[Action] = []
    try:
        data = _run_orfix(mod_root, "preview", _PREVIEW_TIMEOUT)
    except Exception as exc:
        actions.append(Action(
            kind=_KIND, rule="ORFIX-ERR", title="ORFix 预检失败（不影响其他修复步骤）",
            detail=str(exc)[:500], severity="warn", error=str(exc)[:500],
        ))
    else:
        actions.extend(_fix_actions(data, mod_root, applied=False))
        actions.extend(_error_actions(data.get("errors")))
        info = _summary_info(data, mod_root)
        if info is not None:
            actions.append(info)
    actions.extend(_flat_normal_plan(mod_root))
    return actions


def apply(mod_root: Path | str, backup_dir: Path | str) -> list[Action]:
    """执行 ORFix normal 修复 + 平法线兜底；失败降级为 warn，不抛异常。"""
    mod_root = Path(mod_root)
    backup_dir = Path(backup_dir)
    actions: list[Action] = []

    # 1) 备份 ORFix 可能触碰的全部 INI（它按目录扫描所有非 disabled 的 INI）
    try:
        all_inis = scanner.iter_all_inis(mod_root)
        rels = [fsutil.rel_to(p, mod_root) for p in all_inis]
        if rels:
            fsutil.backup_files(mod_root, backup_dir, rels)
    except Exception as exc:
        actions.append(Action(
            kind=_KIND, rule="ORFIX-ERR", title="ORFix 备份 INI 失败，已跳过 ORFix 修复",
            detail=str(exc)[:500], severity="warn", error=str(exc)[:500],
        ))
    else:
        try:
            data = _run_orfix(mod_root, "normal", _NORMAL_TIMEOUT)
        except Exception as exc:
            actions.append(Action(
                kind=_KIND, rule="ORFIX-ERR", title="ORFix 修复失败（不影响其他修复步骤）",
                detail=str(exc)[:500], severity="warn", error=str(exc)[:500],
            ))
        else:
            actions.extend(_fix_actions(data, mod_root, applied=True))
            actions.extend(_error_actions(data.get("errors")))
            if not actions:
                nd = sum(1 for r in (data.get("records") or []) if r.get("decision") == "needs_diagnosis")
                blk = sum(1 for r in (data.get("records") or []) if r.get("decision") == "blocked")
                actions.append(Action(
                    kind=_KIND, rule="ORFIX-INFO",
                    title="ORFix 预检完成：无可自动修复项（未修改 INI）",
                    detail=f"扫描 {int(data.get('scanned') or 0)} 个 INI；{nd} 项待诊断、{blk} 项被安全策略拦截（保守策略，非故障）。",
                    severity="info",
                ))

    # 2) 平法线兜底（ORFix 不适用/不处理贴图缺失时）
    actions.extend(_flat_normal_apply(mod_root, backup_dir))
    return actions


def rollback(mod_root: Path | str) -> dict:
    """调用 ORFix 自带 rollback 恢复其 manifest 中的 INI（pipeline 回滚之外的兜底）。"""
    mod_root = Path(mod_root)
    try:
        data = _run_orfix(mod_root, "rollback", _ROLLBACK_TIMEOUT)
    except Exception as exc:
        return {"ok": False, "modified": 0, "changes": [], "errors": [str(exc)], "message": f"ORFix 回滚失败：{exc}"}
    errors = [str(e) for e in (data.get("errors") or [])]
    restored = int(data.get("modified") or 0)
    changes = [str(c) for c in (data.get("changes") or [])]
    return {
        "ok": not errors,
        "modified": restored,
        "changes": changes,
        "errors": errors,
        "message": (f"ORFix 回滚完成：恢复 {restored} 个 INI" if not errors else "；".join(errors)[:300]),
    }
