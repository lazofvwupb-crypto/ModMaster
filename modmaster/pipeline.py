"""修复 / 扫描 / 导入 / 回滚 的总调度（ModMaster 核心流水线）。

模块顺序：INI 智能编辑（冲突禁用/旧写法）→ 撕裂结构修复 → 7.2 哈希修复 → ORFix/材质修复。
每个修复模块的契约见 CONTRACT.md：plan(mod_root) / apply(mod_root, backup_dir)。
本文件负责：备份目录与 manifest、报告、回滚、导入编排、INI 编辑器的备份。
"""
from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Sequence

from . import config, fsutil, gimipatch, scanner
from .models import Action, ImportResult

# (模块名, 展示名) —— 执行顺序
MODULE_ORDER: list[tuple[str, str]] = [
    ("inifixes", "INI 智能编辑"),
    ("structure", "撕裂结构修复"),
    ("hashfix", "7.2 哈希修复"),
    ("orfix_bridge", "ORFix/材质修复"),
]
MODULE_LABELS = dict(MODULE_ORDER)

ProgressFn = Callable[..., None] | None


def _now() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _now_human() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _safe_name(name: str) -> str:
    bad = '<>:"/\\|?*'
    out = "".join("_" if c in bad else c for c in str(name)).strip(" .")
    return out[:60] or "mod"


def _emit(progress: ProgressFn, stage: str, message: str, mod: str = "", ratio: float | None = None) -> None:
    if progress is None:
        return
    try:
        progress(stage, message, mod, ratio)
    except TypeError:
        try:
            progress(stage, message)
        except Exception:
            pass
    except Exception:
        pass


def _load_module(modname: str):
    return importlib.import_module(f".{modname}", __package__)


def _norm_files(mod_root: Path, files: Iterable[str]) -> list[str]:
    out: list[str] = []
    for f in files or []:
        rel = fsutil.rel_to(f, mod_root) if os.path.isabs(str(f)) else str(f).replace("\\", "/")
        if rel not in out:
            out.append(rel)
    return out


def _action_dict(mod_root: Path, a: Action | dict) -> dict:
    if isinstance(a, dict):
        d = dict(a)
    else:
        d = a.to_dict()
    d["files"] = _norm_files(mod_root, d.get("files", []))
    d.setdefault("kind", "info")
    d.setdefault("rule", "")
    d.setdefault("title", "")
    d.setdefault("detail", "")
    d.setdefault("severity", "fix")
    d.setdefault("applied", False)
    d.setdefault("error", "")
    return d


def _file_snapshot(root: Path) -> set[str]:
    """mod 内全部文件的相对路径集合（含禁用文件，用于识别新建文件）。"""
    out: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in {"__pycache__"}]
        cur = Path(dirpath)
        for fn in filenames:
            try:
                out.add((cur / fn).relative_to(root).as_posix())
            except ValueError:
                pass
    return out


# ORFix 在 mod 目录内生成的审计产物（报告 json/log、ORFix 自己的 .bak 与回滚清单）
_ORFIX_BAK_RE = re.compile(r"_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_\d{6}\.bak$", re.IGNORECASE)


def _is_orfix_artifact(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1].lower()
    return name.startswith("orfixrepair_") or bool(_ORFIX_BAK_RE.search(name))


def _stash_orfix_artifacts(mod_root: Path, paths_before: set[str], backup_dir: Path) -> list[str]:
    """把 ORFix 在 mod 目录里新生成的报告/备份文件挪到 backup_dir/_orfix_meta，
    保持 Mods 目录干净（3DMigoto 不会看到任何多余文件），回滚时也不会误还原它们。"""
    moved: list[str] = []
    for rel in sorted(_file_snapshot(mod_root) - paths_before):
        if not _is_orfix_artifact(rel):
            continue
        src = mod_root / rel
        dst = backup_dir / "_orfix_meta" / rel
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            moved.append(rel)
        except OSError:
            pass
    return moved


# ---------------------------------------------------------------------------
# 扫描（只读）
# ---------------------------------------------------------------------------
def plan_mod(mod_root: Path | str, modules: Sequence[str] | None = None, progress: ProgressFn = None) -> list[dict]:
    """只读扫描单个 mod，返回全部待修/警告/提示项（dict 列表）。"""
    mod_root = Path(mod_root)
    names = list(modules) if modules else [m for m, _ in MODULE_ORDER]
    all_actions: list[dict] = []
    if not mod_root.is_dir():
        return [{"kind": "info", "rule": "MOD-MISSING", "title": "Mod 目录不存在", "detail": str(mod_root),
                 "files": [], "severity": "warn", "applied": False, "error": ""}]
    before = _file_snapshot(mod_root)
    for modname in names:
        label = MODULE_LABELS.get(modname, modname)
        _emit(progress, "scan", f"正在扫描：{label}", mod_root.name)
        try:
            mod = _load_module(modname)
            acts = mod.plan(mod_root) or []
            for a in acts:
                all_actions.append(_action_dict(mod_root, a))
        except Exception as exc:  # 模块缺失或异常：降级为警告
            all_actions.append({
                "kind": "info", "rule": f"{modname.upper()}-ERR", "title": f"{label} 扫描失败",
                "detail": f"{type(exc).__name__}: {exc}", "files": [], "severity": "warn",
                "applied": False, "error": str(exc),
            })
    # 清理 plan 过程可能产生的临时预览产物（ORFix preview 会在 mod 目录写 .json + .log）
    after = _file_snapshot(mod_root)
    for rel in sorted(after - before):
        name = rel.rsplit("/", 1)[-1].lower()
        if name.startswith("orfixrepair_"):
            try:
                (mod_root / rel).unlink()
            except OSError:
                pass
    # GIMI 旧加载器顶点上限：顶点数 > 220,000 的 Mod 在 GIMI 1.3.16 下会缺件 / 向中心放射状撕裂
    try:
        vinfo = gimipatch.mod_vertex_info(mod_root)
        vmax = int(vinfo.get("max", 0))
        if vmax > gimipatch.GIMI_LEGACY_VERTEX_LIMIT:
            lst = gimipatch.loader_status()
            if lst.get("state") == "legacy":
                all_actions.append({
                    "kind": "info", "rule": "GIMI-VTX-LIMIT",
                    "title": f"顶点数 {vmax:,} 超过 GIMI 加载器上限 {gimipatch.GIMI_LEGACY_VERTEX_LIMIT:,} → 会缺件 / 撕裂",
                    "detail": ("该 Mod 顶点数超过 GIMI 自带 3DMigoto 1.3.16 的 VertexLimitRaise 上限"
                               f"（8.8MB = {gimipatch.GIMI_LEGACY_VERTEX_LIMIT:,} 顶点 × {gimipatch.GIMI_BYTES_PER_VERTEX} 字节）："
                               "顶点号超过上限的部件会消失，跨上限的三角形被拉到原点，表现为缺件和「向中心放射状撕裂」。\n"
                               "修复时会自动把 GIMI\\d3d11.dll 的顶点上限扩容到 15.2MB（380,000 顶点，先备份 d3d11.dll.bak-orig-8800000，"
                               "可在「更多工具 → 🩹 顶点上限扩容」里恢复）；也可以改用 XXMI Launcher 自带的新版 DLL（原生支持 override_vertex_count）。"),
                    "files": [], "severity": "warn", "applied": False, "error": "",
                })
    except Exception as exc:
        all_actions.append({
            "kind": "info", "rule": "GIMI-VTX-ERR", "title": "GIMI 顶点上限检查失败",
            "detail": f"{type(exc).__name__}: {exc}", "files": [], "severity": "warn",
            "applied": False, "error": str(exc),
        })
    return all_actions


def scan_mods(mods_dir: Path | str | None = None, progress: ProgressFn = None) -> dict[str, list[dict]]:
    """扫描 Mods 下所有 mod，返回 {mod_name: [actions]}（仅含有发现的 mod 也可调用方判断）。"""
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    out: dict[str, list[dict]] = {}
    mods = scanner.list_mod_dirs(md)
    for i, m in enumerate(mods):
        _emit(progress, "scan", f"扫描 {m.name}（{i + 1}/{len(mods)}）", m.name, i / max(1, len(mods)))
        out[m.name] = plan_mod(m, progress=progress)
    _emit(progress, "scan", "扫描完成", "", 1.0)
    return out


# ---------------------------------------------------------------------------
# 修复（就地 + 备份 + 报告）
# ---------------------------------------------------------------------------
def _run_repair(
    mod_root: Path,
    backup_dir: Path,
    modules: Sequence[str] | None = None,
    progress: ProgressFn = None,
    label: str = "",
) -> dict:
    """在 mod_root 上就地执行全部修复模块；返回原始结果（不写 manifest/报告）。"""
    mod_root = Path(mod_root)
    backup_dir = Path(backup_dir)
    t0 = time.time()
    names = list(modules) if modules else [m for m, _ in MODULE_ORDER]
    before = scanner.quick_stats(mod_root)
    paths_before = _file_snapshot(mod_root)
    actions: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []
    per_module: dict[str, dict] = {}
    total = len(names)
    for idx, modname in enumerate(names):
        label_m = MODULE_LABELS.get(modname, modname)
        _emit(progress, "repair", f"修复中：{label_m}", label or mod_root.name, idx / max(1, total))
        mt0 = time.time()
        try:
            mod = _load_module(modname)
            acts = mod.apply(mod_root, backup_dir) or []
            for a in acts:
                d = _action_dict(mod_root, a)
                actions.append(d)
                if d.get("severity") == "warn" and not d.get("applied"):
                    warnings.append(f"[{d['rule']}] {d['title']}")
                if d.get("error"):
                    errors.append(f"[{d['rule']}] {d['error']}")
            per_module[modname] = {"ok": True, "actions": len(acts), "seconds": round(time.time() - mt0, 2)}
        except Exception as exc:
            tb = traceback.format_exc(limit=3)
            errors.append(f"{label_m} 失败：{type(exc).__name__}: {exc}")
            actions.append({
                "kind": "info", "rule": f"{modname.upper()}-ERR", "title": f"{label_m} 执行失败",
                "detail": f"{type(exc).__name__}: {exc}", "files": [], "severity": "warn",
                "applied": False, "error": str(exc),
            })
            per_module[modname] = {"ok": False, "error": str(exc), "seconds": round(time.time() - mt0, 2)}
    # ORFix 会把报告/自身备份写进 mod 目录：统一挪到备份目录的 _orfix_meta，保持 Mods 干净
    _stash_orfix_artifacts(mod_root, paths_before, backup_dir)
    _emit(progress, "repair", "校验收尾…", label or mod_root.name, 0.95)

    # 顶点上限：Mod 顶点数超过 GIMI 旧加载器上限时，自动给 GIMI d3d11.dll 扩容（全局一次、幂等、先备份）
    try:
        vinfo = gimipatch.mod_vertex_info(mod_root)
        if int(vinfo.get("max", 0)) > gimipatch.GIMI_LEGACY_VERTEX_LIMIT and gimipatch.loader_status().get("state") == "legacy":
            _emit(progress, "repair", "扩容 GIMI 顶点上限（8.8MB → 15.2MB）…", label or mod_root.name, 0.94)
            res = gimipatch.patch_loader()
            if res.get("ok"):
                actions.append({
                    "kind": "info", "rule": "GIMI-VTX-PATCH",
                    "title": "GIMI 加载器顶点上限已扩容：8.8MB → 15.2MB（380,000 顶点）",
                    "detail": res.get("message", ""), "files": [], "severity": "fix",
                    "applied": True, "error": "",
                })
            else:
                actions.append({
                    "kind": "info", "rule": "GIMI-VTX-PATCH-FAIL",
                    "title": "GIMI 加载器顶点上限扩容失败（超过 220,000 顶点的 Mod 会缺件 / 撕裂）",
                    "detail": res.get("message", ""), "files": [], "severity": "warn",
                    "applied": False, "error": res.get("message", ""),
                })
    except Exception as exc:
        actions.append({
            "kind": "info", "rule": "GIMI-VTX-ERR", "title": "GIMI 顶点上限扩容失败",
            "detail": f"{type(exc).__name__}: {exc}", "files": [], "severity": "warn",
            "applied": False, "error": str(exc),
        })

    # 计算实际变更与新建文件
    changed: list[str] = []
    if backup_dir.is_dir():
        for src in sorted(backup_dir.rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(backup_dir).as_posix()
            if rel == "manifest.json" or rel.startswith("_orfix_meta/"):
                continue
            cur = mod_root / rel
            if not cur.is_file() or not fsutil.same_file_content(src, cur):
                changed.append(rel)
    paths_after = _file_snapshot(mod_root)
    created = sorted(paths_after - paths_before)
    after = scanner.quick_stats(mod_root)
    applied = [a for a in actions if a.get("applied")]
    # 没改任何东西且没有备份 → 删除空备份目录
    if not changed and not created and not applied:
        if backup_dir.is_dir():
            shutil.rmtree(backup_dir, ignore_errors=True)
        backup_dir_str = ""
    else:
        backup_dir_str = str(backup_dir)
    _emit(progress, "repair", "完成", label or mod_root.name, 1.0)
    return {
        "ok": not errors,
        "mod_name": label or mod_root.name,
        "mod_root": str(mod_root),
        "backup_dir": backup_dir_str,
        "actions": actions,
        "applied": applied,
        "changed_files": changed,
        "created_files": created,
        "warnings": warnings,
        "errors": errors,
        "before": before,
        "after": after,
        "duration": round(time.time() - t0, 2),
        "per_module": per_module,
    }


def _write_manifest(backup_dir: Path, kind: str, mod_root: Path, name: str, raw: dict, extra: dict | None = None) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "type": kind,
        "mod_root": str(Path(mod_root).resolve()),
        "name": name,
        "ts": _now(),
        "time": _now_human(),
        "created": raw.get("created_files", []),
        "changed": raw.get("changed_files", []),
        "applied": [a for a in raw.get("applied", [])],
        "warnings": raw.get("warnings", []),
        "errors": raw.get("errors", []),
        "rolled_back": False,
    }
    if extra:
        manifest.update(extra)
    (backup_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def _action_md_line(a: dict) -> str:
    sev = a.get("severity", "info")
    icon = "✅" if a.get("applied") else ("⚠️" if sev == "warn" else "ℹ️")
    title = (a.get("title") or "").replace("|", "／").replace("\n", " ")
    detail = (a.get("detail") or "").replace("|", "／").replace("\n", " ")
    files = ", ".join(f"`{f}`" for f in a.get("files", [])[:4])
    if len(a.get("files", [])) > 4:
        files += f" 等 {len(a['files'])} 个"
    return f"| {icon} | {a.get('rule', '')} | {title} | {detail} | {files} |"


def write_report(kind: str, name: str, raw: dict, extra_lines: list[str] | None = None) -> tuple[str, str]:
    """写 Markdown + JSON 报告，返回 (md_path, json_path)。"""
    config.ensure_dirs()
    ts = _now()
    base = config.REPORT_DIR / f"{kind}_{_safe_name(name)}_{ts}"
    n = 1
    # 注意：不要用 Path.with_suffix —— mod 名里带点（如 "Xianyun ChenyuVale v1.2"）时
    # with_suffix 会把 ".2_20261217_052152" 当成后缀整段替换，报告名塌成 "... v1.md"，
    # 若该文件已存在则会无限循环（while 条件永远成立，CPU 打满、一键修复卡死）。
    while Path(f"{base}.md").exists():
        n += 1
        if n > 999:
            base = config.REPORT_DIR / f"{kind}_{_safe_name(name)}_{ts}_{os.getpid()}"
            break
        base = config.REPORT_DIR / f"{kind}_{_safe_name(name)}_{ts}_{n}"
    md = Path(f"{base}.md")
    js = Path(f"{base}.json")

    a = raw.get("applied", [])
    warns = [x for x in raw.get("actions", []) if x.get("severity") == "warn" and not x.get("applied")]
    infos = [x for x in raw.get("actions", []) if x.get("severity") == "info" and not x.get("applied")]
    lines: list[str] = []
    lines.append(f"# ModMaster 修复报告 · {name}")
    lines.append("")
    lines.append(f"- 时间：{_now_human()}")
    lines.append(f"- 类型：{kind}")
    lines.append(f"- 位置：`{raw.get('mod_root', '')}`")
    if raw.get("backup_dir"):
        lines.append(f"- 备份：`{raw['backup_dir']}`（可在应用内一键回滚）")
    lines.append(f"- 耗时：{raw.get('duration', 0)} 秒")
    if raw.get("before") and raw.get("after"):
        lines.append(f"- 修复前：{raw['before'].get('size_text')}，活动 INI {raw['before'].get('active_inis')} 个")
        lines.append(f"- 修复后：{raw['after'].get('size_text')}，活动 INI {raw['after'].get('active_inis')} 个")
    lines.append("")
    if extra_lines:
        for ln in extra_lines:
            lines.append(ln)
        lines.append("")

    if a:
        lines.append(f"## 已自动修复（{len(a)} 项）")
        lines.append("")
        lines.append("| 状态 | 规则 | 项目 | 说明 | 文件 |")
        lines.append("|---|---|---|---|---|")
        for x in a:
            lines.append(_action_md_line(x))
        lines.append("")
    else:
        lines.append("## 已自动修复（0 项）")
        lines.append("")
        lines.append("未发现可自动修复的问题。")
        lines.append("")
    if warns:
        lines.append(f"## 需注意 / 无法自动修复（{len(warns)} 项）")
        lines.append("")
        lines.append("| 状态 | 规则 | 项目 | 说明 | 文件 |")
        lines.append("|---|---|---|---|---|")
        for x in warns:
            lines.append(_action_md_line(x))
        lines.append("")
    if infos:
        lines.append(f"## 提示（{len(infos)} 项）")
        lines.append("")
        for x in infos[:40]:
            lines.append(f"- **{x.get('title', '')}**：{x.get('detail', '')}")
        lines.append("")
    if raw.get("changed_files"):
        lines.append("## 实际变更文件")
        lines.append("")
        for f in raw["changed_files"]:
            lines.append(f"- `{f}`")
        lines.append("")
    if raw.get("created_files"):
        lines.append("## 新增文件")
        lines.append("")
        for f in raw["created_files"]:
            lines.append(f"- `{f}`")
        lines.append("")
    if raw.get("errors"):
        lines.append("## 错误")
        lines.append("")
        for e in raw["errors"]:
            lines.append(f"- {e}")
        lines.append("")
    lines.append("---")
    lines.append("回滚：在应用中选择该 Mod →「回滚上次修复」，或把备份目录内容覆盖回 Mod 目录。")
    lines.append("提示：修复完成后切回游戏按 F10 重载 mod；若个别角色仍异常，可回滚后单独排查。")
    md.write_text("\n".join(lines), encoding="utf-8")
    js.write_text(json.dumps({"kind": kind, "name": name, "time": _now_human(), **raw}, ensure_ascii=False, indent=2,
                             default=str), encoding="utf-8")
    return str(md), str(js)


def repair_mod(
    mod_root: Path | str,
    name: str | None = None,
    backup_root: Path | str | None = None,
    modules: Sequence[str] | None = None,
    progress: ProgressFn = None,
    write_report_file: bool = True,
) -> dict:
    """修复单个 mod（就地），写 manifest 与报告。返回结果 dict。"""
    mod_root = Path(mod_root)
    config.ensure_dirs()
    nm = name or mod_root.name
    bdir = Path(backup_root) if backup_root else config.BACKUP_ROOT
    backup_dir = bdir / f"{_safe_name(nm)}_{_now()}"
    n = 1
    while backup_dir.exists():
        n += 1
        backup_dir = bdir / f"{_safe_name(nm)}_{_now()}_{n}"
    _emit(progress, "repair", f"开始修复 {nm}", nm, 0.0)
    raw = _run_repair(mod_root, backup_dir, modules=modules, progress=progress, label=nm)
    # 如果没变化，用空备份目录名重写
    if raw.get("backup_dir"):
        _write_manifest(backup_dir, "repair", mod_root, nm, raw)
    if write_report_file:
        raw["report_md"], raw["report_json"] = write_report("修复", nm, raw)
    return raw


def repair_all(
    mods_dir: Path | str | None = None,
    progress: ProgressFn = None,
    only_issues: bool = False,
) -> list[dict]:
    """一键修复 Mods 下全部 mod（可选仅处理有问题的）。"""
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    mods = scanner.list_mod_dirs(md)
    results: list[dict] = []
    total = len(mods)
    for i, m in enumerate(mods):
        _emit(progress, "repair", f"处理 {m.name}（{i + 1}/{total}）", m.name, i / max(1, total))
        if only_issues:
            try:
                issues = plan_mod(m)
            except Exception:
                issues = []
            if not issues:
                continue
        try:
            res = repair_mod(m, progress=progress)
        except Exception as exc:
            res = {
                "ok": False, "mod_name": m.name, "mod_root": str(m), "backup_dir": "",
                "actions": [], "applied": [], "changed_files": [], "created_files": [],
                "warnings": [], "errors": [f"{type(exc).__name__}: {exc}"],
                "before": {}, "after": {}, "duration": 0,
            }
        res["mod_name"] = m.name
        results.append(res)
    _emit(progress, "repair", "全部处理完成", "", 1.0)
    return results


# ---------------------------------------------------------------------------
# 回滚
# ---------------------------------------------------------------------------
def _find_manifests() -> list[tuple[Path, dict]]:
    out: list[tuple[Path, dict]] = []
    if not config.BACKUP_ROOT.is_dir():
        return out
    for p in config.BACKUP_ROOT.rglob("manifest.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            out.append((p.parent, data))
        except Exception:
            continue
    out.sort(key=lambda x: (x[1].get("ts", ""), x[0].stat().st_mtime), reverse=True)
    return out


def latest_backup_for(mod_root: Path | str) -> tuple[Path, dict] | None:
    target = str(Path(mod_root).resolve()).lower()
    for bdir, data in _find_manifests():
        if data.get("rolled_back"):
            continue
        if str(data.get("mod_root", "")).lower() == target:
            # 也兼容 import 场景：mod_root 指向已安装目录
            return bdir, data
    return None


def rollback_mod(mod_root: Path | str) -> dict:
    """回滚某 mod 最近一次操作。

    - 修复（type=repair）：还原被修改的文件、删除修复时新建的文件；
    - 导入（type=import）：撤销导入——把 Mod 目录移入 Mods/_backups（不删除文件），
      若导入时覆盖过旧版本则把旧版本恢复回原位。
    """
    mod_root = Path(mod_root)
    found = latest_backup_for(mod_root)
    if not found:
        return {"ok": False, "message": "没有找到该 Mod 的可回滚备份（可能尚未修复过）", "restored": [], "removed": []}
    bdir, data = found
    if data.get("type") == "import":
        return _rollback_import(mod_root, bdir, data)
    removed: list[str] = []
    errors: list[str] = []
    # 先删掉修复时新建的文件（ORFix 报告/平法线等），再还原备份
    for rel in data.get("created", []):
        rel = str(rel).replace("\\", "/")
        if ".." in rel.split("/"):
            continue
        p = mod_root / rel
        try:
            if p.is_file():
                p.unlink()
                removed.append(rel)
        except OSError as exc:
            errors.append(f"无法删除 {rel}: {exc}")
    restored = fsutil.restore_backup(bdir, mod_root)
    data["rolled_back"] = True
    data["rolled_back_at"] = _now_human()
    try:
        (bdir / "manifest.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    msg = f"已回滚：还原 {len(restored)} 个文件" + (f"，移除 {len(removed)} 个新建文件" if removed else "")
    if errors:
        msg += f"（{len(errors)} 个警告）"
    return {"ok": True, "message": msg, "restored": restored, "removed": removed, "errors": errors, "kind": "repair",
            "backup_dir": str(bdir)}


def _rollback_import(installed: Path, bdir: Path, data: dict) -> dict:
    """撤销一次导入：Mod 目录移入 Mods/_backups（保留文件不删除）；恢复被覆盖的旧版本。"""
    installed = Path(data.get("mod_root") or installed)
    mods_dir = installed.parent
    backups_dir = mods_dir / "_backups"
    removed: list[str] = []
    restored: list[str] = []
    errors: list[str] = []
    parts: list[str] = []
    if installed.is_dir():
        try:
            backups_dir.mkdir(parents=True, exist_ok=True)
            ts = _now()
            dst = backups_dir / f"removed_{_safe_name(installed.name)}_{ts}"
            n = 2
            while dst.exists():
                n += 1
                dst = backups_dir / f"removed_{_safe_name(installed.name)}_{ts}_{n}"
            shutil.move(str(installed), str(dst))
            removed.append(installed.name)
            parts.append(f"Mod 已移入 Mods\\_backups\\{dst.name}")
        except OSError as exc:
            errors.append(f"无法移除 {installed.name}: {exc}")
    else:
        parts.append("Mod 目录已不存在，无需移除")
    old_backup = str(data.get("replaced_backup") or "")
    if old_backup:
        old_p = Path(old_backup)
        if old_p.is_dir() and not installed.exists():
            try:
                shutil.move(str(old_p), str(installed))
                restored.append(installed.name)
                parts.append("已恢复导入前的旧版本")
            except OSError as exc:
                errors.append(f"无法恢复旧版本：{exc}")
        elif installed.exists():
            parts.append(f"旧版本仍在 {old_backup}")
    data["rolled_back"] = True
    data["rolled_back_at"] = _now_human()
    try:
        (bdir / "manifest.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    msg = "已回滚导入：" + "，".join(parts)
    if errors:
        msg += f"（{len(errors)} 个警告）"
    return {"ok": not errors, "message": msg, "restored": restored, "removed": removed, "errors": errors,
            "kind": "import", "backup_dir": str(bdir)}


# ---------------------------------------------------------------------------
# 导入（解压 → 定位 mod → 修复 → 安装 → 报告/清单）
# ---------------------------------------------------------------------------
def _unique_dest(mods_dir: Path, base: str) -> Path:
    out = mods_dir / base
    if not out.exists():
        return out
    n = 2
    while (mods_dir / f"{base}_{n}").exists():
        n += 1
    return mods_dir / f"{base}_{n}"


def delete_mod(
    name_or_path: str | Path,
    mods_dir: Path | str | None = None,
    reason: str = "",
) -> dict:
    """删除（移入回收站）一个已安装 Mod：`Mods\\_backups\\deleted_<name>_<时间>`。

    不真正销毁文件，可随时从 `_backups` 手动移回；返回 {ok, name, moved_to, message}。
    """
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    target: Path | None = None
    p = Path(name_or_path)
    if p.is_dir():
        target = p
    else:
        cand = md / str(name_or_path)
        if cand.is_dir():
            target = cand
    if target is None or not target.is_dir():
        return {"ok": False, "name": str(name_or_path), "moved_to": "", "message": "Mod 不存在"}
    try:
        target_res = target.resolve()
        md_res = md.resolve()
    except OSError as exc:
        return {"ok": False, "name": target.name, "moved_to": "", "message": f"路径解析失败：{exc}"}
    # 安全校验：只允许移除 Mods 下的顶层普通 Mod 目录，绝不动 Mods 根 / 保留目录
    if target_res.parent != md_res or target.name in config.RESERVED_MOD_DIRS or target.name.startswith("."):
        return {"ok": False, "name": target.name, "moved_to": "",
                "message": "拒绝删除：只允许删除 Mods 下的普通 Mod 目录"}
    bin_dir = md / "_backups"
    bin_dir.mkdir(parents=True, exist_ok=True)
    dest = bin_dir / f"deleted_{target.name}_{_now()}"
    n = 2
    while dest.exists():
        dest = bin_dir / f"deleted_{target.name}_{_now()}_{n}"
        n += 1
    try:
        shutil.move(str(target), str(dest))
    except Exception as exc:
        return {"ok": False, "name": target.name, "moved_to": "", "message": f"删除失败：{exc}"}
    return {"ok": True, "name": target.name, "moved_to": str(dest),
            "message": f"已移除 {target.name}（移入回收站 _backups，可手动移回）" + (f"；{reason}" if reason else "")}


def disable_mod(
    name_or_path: str | Path,
    mods_dir: Path | str | None = None,
    reason: str = "",
) -> dict:
    """禁用一个已安装 Mod：只把活动 INI 改名为 `DISABLED_*`，文件全部保留，可随时再启用。

    与 delete_mod 相同的安全边界（只允许 Mods 顶层普通 Mod 目录）；已禁用时幂等返回 changed=False。
    返回 {ok, name, changed, message}。
    """
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    target: Path | None = None
    p = Path(name_or_path)
    if p.is_dir():
        target = p
    else:
        cand = md / str(name_or_path)
        if cand.is_dir():
            target = cand
    if target is None or not target.is_dir():
        return {"ok": False, "name": str(name_or_path), "changed": False, "message": "Mod 不存在"}
    try:
        target_res = target.resolve()
        md_res = md.resolve()
    except OSError as exc:
        return {"ok": False, "name": target.name, "changed": False, "message": f"路径解析失败：{exc}"}
    if target_res.parent != md_res or target.name in config.RESERVED_MOD_DIRS or target.name.startswith("."):
        return {"ok": False, "name": target.name, "changed": False,
                "message": "拒绝操作：只允许禁用 Mods 下的普通 Mod 目录"}
    try:
        if not scanner.has_active_ini(target):
            return {"ok": True, "name": target.name, "changed": False,
                    "message": f"{target.name} 已是禁用状态（没有活动 INI）"}
        importer = _load_module("importer")
        res = importer.set_enabled(target, False)
    except Exception as exc:
        return {"ok": False, "name": target.name, "changed": False, "message": f"禁用失败：{exc}"}
    if not res.get("ok"):
        return {"ok": False, "name": target.name, "changed": False,
                "message": f"禁用失败：{res.get('message', '')}"}
    changed = bool(res.get("changed"))
    return {"ok": True, "name": target.name, "changed": changed,
            "message": f"已禁用 {target.name}（文件保留，可随时重新启用）" + (f"；{reason}" if reason else "")}


# ---------------------------------------------------------------------------
# 多版本包：一个文件夹装同一角色的多个版本，游戏内切换，同一时间只启用一个
# ---------------------------------------------------------------------------
_VARIANT_PAREN_RE = re.compile(r"^(.*?)\s*[\(\[（【]([^()\[\]（）【】]*)[\)\]）】]\s*$")
_VARIANT_VER_RE = re.compile(r"^(.*?)[\s_\-]+v(\d+)\s*$", re.IGNORECASE)


def _variant_parts(name: str) -> tuple[str, str]:
    """解析多版本包命名：`ImmersiveTartaglia (v1)` → ("ImmersiveTartaglia", "v1")；
    没有括注/版本后缀 → (name, "")。"""
    n = (name or "").strip()
    m = _VARIANT_PAREN_RE.match(n)
    if m and len(m.group(1).strip()) >= 4:
        return m.group(1).strip(), m.group(2).strip()
    m = _VARIANT_VER_RE.match(n)
    if m and len(m.group(1).strip()) >= 4:
        return m.group(1).strip(), f"v{m.group(2)}"
    return n, ""


def _alias_key(text: str) -> str:
    """名字比较用的小写归一化（去空格/分隔符，保留中英日韩文字）。"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+", "", (text or "").lower())


def _group_plan_items(named: list[tuple[Path, str]]) -> list[dict]:
    """把同一批导入里「同角色 + 同名前缀 + 括注版本」的多个根合并成一个多版本包（安装为一个 Mod 文件夹）。

    例：`ImmersiveTartaglia (v1)` / `(v2)` / `(v3)` / `(v4 - manual)` → 一个包 `ImmersiveTartaglia`，
    内含 v1 / v2 / v3 / v4 - manual 四个版本；安装后只启用其中一个（其余禁用，可在软件内「🔀 切换版本」切换，
    游戏内也能用 mod 自带的按键切换）。名称没有版本后缀、或角色识别不一致的根保持独立安装。

    返回安装项列表（保持原顺序）：
      {"kind": "single", "name": nm, "root": r}
      {"kind": "group", "name": base, "variants": [{"root": r, "orig": nm, "label": label}, ...]}
    """
    try:
        from . import chars as chars_mod
    except Exception:
        chars_mod = None
    buckets: dict[str, list[tuple[Path, str, str]]] = {}
    order: list[str] = []
    for r, nm in named:
        base, label = _variant_parts(nm)
        key = _alias_key(base)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append((r, nm, label))
    items: list[dict] = []
    for key in order:
        members = buckets[key]
        base = _variant_parts(members[0][1])[0]
        can_group = len(members) >= 2 and all(lbl for _, _, lbl in members) and len(key) >= 4
        if can_group and chars_mod is not None:
            ids: set[str] = set()
            for rr, nm, _lbl in members:
                try:
                    cid = (chars_mod.identify([nm], rr).get("character") or {}).get("char_id") or ""
                except Exception:
                    cid = ""
                if cid:
                    ids.add(cid)
            if len(ids) > 1:
                can_group = False
        if can_group:
            labels: list[str] = []
            for _rr, _nm, lbl in members:
                safe = _safe_name(lbl) or "main"
                cand = safe
                n = 2
                while cand.lower() in {x.lower() for x in labels}:
                    cand = f"{safe}_{n}"
                    n += 1
                labels.append(cand)
            items.append({
                "kind": "group",
                "name": _safe_name(base),
                "variants": [
                    {"root": rr, "orig": nm, "label": labels[i]}
                    for i, (rr, nm, _lbl) in enumerate(members)
                ],
            })
            continue
        for rr, nm, _lbl in members:
            items.append({"kind": "single", "name": _safe_name(nm), "root": rr})
    return items


def _choose_default_variant(labels: list[str]) -> str:
    """默认启用哪个版本：优先名字含 manual / 手动（游戏内可随意切换），否则第一个。"""
    for lbl in labels:
        low = lbl.lower()
        if "manual" in low or "手动" in low:
            return lbl
    return labels[0] if labels else ""


def list_variants(mod_root: Path | str, stats: bool = True) -> list[dict]:
    """列出多版本包的各个版本（直属子目录，各自是一个完整 Mod）。

    判定：mod_root 根级没有活动 INI（否则就是普通 Mod），且至少有 2 个直属子目录根上有 INI。
    非多版本包返回 []。返回 [{name, path, enabled, active_inis, size_text, files}]。
    """
    from .inifile import is_disabled_name
    root = Path(mod_root)
    if not root.is_dir():
        return []
    try:
        if any(p.parent == root for p in scanner.iter_active_inis(root)):
            return []
    except Exception:
        pass
    out: list[dict] = []
    try:
        children = [d for d in root.iterdir() if d.is_dir()]
    except OSError:
        return []
    for d in sorted(children, key=lambda x: x.name.lower()):
        if d.name in config.RESERVED_MOD_DIRS or d.name.startswith("."):
            continue
        inis = [p for p in d.glob("*.ini") if p.is_file()]
        if not inis:
            continue
        active = [p for p in inis if not is_disabled_name(p.name)]
        st = {"size_text": "?", "files": 0}
        if stats:
            try:
                st = scanner.quick_stats(d)
            except Exception:
                st = {"active_inis": 0, "size_bytes": 0, "size_text": "?", "files": 0, "dds": 0}
        out.append({
            "name": d.name,
            "path": str(d),
            "enabled": bool(active),
            "active_inis": len(active),
            "size_text": st.get("size_text", "?"),
            "files": st.get("files", 0),
        })
    return out if len(out) >= 2 else []


def switch_variant(mod_dir: Path | str, variant: str) -> dict:
    """切换多版本包：只启用 `variant`（子目录名），禁用其它版本；不删除任何文件。

    返回 {ok, active, changed, errors, message}。
    """
    root = Path(mod_dir)
    vs = list_variants(root)
    if not vs:
        return {"ok": False, "active": "", "changed": [], "errors": [],
                "message": "这个 Mod 不是多版本包（没有可切换的子版本）"}
    target = next((v for v in vs if v["name"] == variant), None)
    if target is None:
        return {"ok": False, "active": "", "changed": [], "errors": [],
                "message": f"找不到版本「{variant}」"}
    importer = _load_module("importer")
    changed: list[str] = []
    errors: list[str] = []
    for v in vs:
        if v["name"] == target["name"]:
            if not v["enabled"]:
                try:
                    r = importer.set_enabled(Path(v["path"]), True)
                    if r.get("ok"):
                        changed.append(v["name"])
                    else:
                        errors.append(f"{v['name']}: {r.get('message', '')}")
                except Exception as exc:
                    errors.append(f"{v['name']}: {exc}")
        else:
            if v["enabled"]:
                try:
                    r = importer.set_enabled(Path(v["path"]), False)
                    if r.get("ok"):
                        changed.append(v["name"])
                    else:
                        errors.append(f"{v['name']}: {r.get('message', '')}")
                except Exception as exc:
                    errors.append(f"{v['name']}: {exc}")
    msg = f"已切换到版本「{target['name']}」" + (f"（其它 {len(vs) - 1} 个版本已禁用）" if len(vs) > 1 else "")
    if errors:
        msg += "；部分失败：" + "；".join(errors)
    return {"ok": not errors, "active": target["name"], "changed": changed, "errors": errors, "message": msg}


def _install_variant_group(
    item: dict,
    work: Path,
    md: Path,
    ts: str,
    *,
    source: str = "",
    do_repair: bool = True,
    modules: Sequence[str] | None = None,
    conflict: str = "ask",
    progress: ProgressFn = None,
    idx: int = 0,
    total: int = 1,
) -> dict:
    """多版本包导入：逐版本修复 → 合并进 `Mods/<包名>/<版本>/` → 只启用默认版本 → 安装为一个 Mod。"""
    base = item["name"]
    variants = item["variants"]
    t0 = time.time()
    backup_dir = config.BACKUP_ROOT / f"import_{_safe_name(base)}_{ts}"
    n = 1
    while backup_dir.exists():
        n += 1
        backup_dir = config.BACKUP_ROOT / f"import_{_safe_name(base)}_{ts}_{n}"
    group_root = work / f"group_{idx}" / _safe_name(base)
    if group_root.exists():
        shutil.rmtree(group_root, ignore_errors=True)
    group_root.mkdir(parents=True, exist_ok=True)
    actions: list[dict] = []
    changed: list[str] = []
    created: list[str] = []
    warnings: list[str] = []
    errors: list[str] = []
    preview_actions: list[dict] = []
    before_stats: list[dict] = []
    after_stats: list[dict] = []
    staging_variants: dict[str, Path] = {}
    try:
        work_res = work.resolve()
    except OSError:
        work_res = work
    for vi, v in enumerate(variants):
        label = v["label"]
        root = Path(v["root"])
        staging = work / f"gstage_{idx}_{vi}" / _safe_name(label)
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.parent.mkdir(parents=True, exist_ok=True)
        try:
            under_work = str(root.resolve()).lower().startswith(str(work_res).lower())
        except Exception:
            under_work = False
        try:
            if under_work:
                shutil.move(str(root), str(staging))
            else:
                shutil.copytree(root, staging, ignore=shutil.ignore_patterns("__pycache__", "Thumbs.db", "desktop.ini"))
        except Exception as exc:
            errors.append(f"[{label}] 准备失败：{exc}")
            continue
        staging_variants[label] = staging
        try:
            preview_actions.extend(plan_mod(staging, modules=modules, progress=progress))
        except Exception:
            pass
        if do_repair:
            _emit(progress, "import", f"智能修复 {base} · {label}…", base,
                  0.3 + 0.35 * (idx + vi / max(1, len(variants))) / max(1, total))
            rv = _run_repair(staging, backup_dir / _safe_name(label), modules=modules,
                             progress=progress, label=f"{base}/{label}")
            actions.extend(rv.get("actions", []))
            changed.extend(f"{label}/{f}" for f in rv.get("changed_files", []))
            created.extend(f"{label}/{f}" for f in rv.get("created_files", []))
            warnings.extend(f"[{label}] {w}" for w in rv.get("warnings", []))
            errors.extend(f"[{label}] {e}" for e in rv.get("errors", []))
            if rv.get("before"):
                before_stats.append(rv["before"])
            if rv.get("after"):
                after_stats.append(rv["after"])
        else:
            try:
                st = scanner.quick_stats(staging)
                before_stats.append(st)
                after_stats.append(st)
            except Exception:
                pass

    if not staging_variants:
        return {"ok": False, "error": "；".join(errors) or "没有可安装的版本", "raw": None,
                "installed": "", "backup_dir": "", "preview_actions": preview_actions, "errors": errors}

    # 只启用默认版本，其余版本禁用（根级 INI 改名 DISABLED_*，文件全部保留，可随时切回）
    chosen = _choose_default_variant(list(staging_variants.keys()))
    importer = _load_module("importer")
    variant_infos: list[dict] = []
    for label, staging in staging_variants.items():
        enabled_now = True
        if label != chosen:
            try:
                r = importer.set_enabled(staging, False)
                enabled_now = False
                if not r.get("ok"):
                    errors.append(f"[{label}] 禁用失败：{r.get('message', '')}")
            except Exception as exc:
                errors.append(f"[{label}] 禁用失败：{exc}")
        target_dir = group_root / _safe_name(label)
        try:
            shutil.move(str(staging), str(target_dir))
        except Exception as exc:
            errors.append(f"[{label}] 合并失败：{exc}")
            continue
        variant_infos.append({"label": label, "enabled": enabled_now, "path": target_dir.name})

    _emit(progress, "import", f"安装 {base} 到 Mods…", base, 0.72 + 0.18 * idx / max(1, total))
    try:
        inst = importer.install_mod(group_root, md, name=base, conflict=conflict)
    except Exception as exc:
        return {"ok": False, "error": str(exc), "raw": None, "installed": "",
                "backup_dir": str(backup_dir), "preview_actions": preview_actions, "errors": errors}
    if not inst.get("ok"):
        return {"ok": False, "error": inst.get("message", "安装失败"), "raw": None, "installed": "",
                "backup_dir": str(backup_dir), "preview_actions": preview_actions, "errors": errors}
    installed = Path(inst["path"])
    final_name = installed.name

    def _sum_stats(stats: list[dict]) -> dict:
        total_bytes = sum(int(s.get("size_bytes", 0) or 0) for s in stats)
        return {
            "size_text": fsutil.human_size(total_bytes),
            "active_inis": sum(int(s.get("active_inis", 0) or 0) for s in stats),
            "size_bytes": total_bytes,
            "files": sum(int(s.get("files", 0) or 0) for s in stats),
            "dds": sum(int(s.get("dds", 0) or 0) for s in stats),
        }

    applied = [a for a in actions if a.get("applied")]
    has_changes = bool(changed or created or applied)
    raw = {
        "ok": not errors,
        "mod_name": final_name,
        "mod_root": str(installed),
        "backup_dir": str(backup_dir) if has_changes else "",
        "actions": actions,
        "applied": applied,
        "changed_files": changed,
        "created_files": created,
        "warnings": warnings,
        "errors": errors,
        "before": _sum_stats(before_stats),
        "after": _sum_stats(after_stats),
        "duration": round(time.time() - t0, 2),
        "per_module": {},
        "variants": variant_infos,
        "default_variant": chosen,
    }
    _write_manifest(backup_dir, "import", installed, final_name, raw,
                    extra={"source": source, "installed": str(installed),
                           "replaced_backup": inst.get("backup") or "",
                           "variants": variant_infos, "default_variant": chosen})
    labels_txt = " / ".join(v["label"] for v in variant_infos)
    raw["report_md"], raw["report_json"] = write_report(
        "导入", final_name, raw,
        extra_lines=[
            f"- 类型：多版本包（{len(variant_infos)} 个版本：{labels_txt}）",
            f"- 安装位置：`{installed}`",
            f"- 默认启用版本：`{chosen}`（其余版本已禁用，可在软件内「🔀 切换版本」切换；游戏内也可用 mod 自带按键切换）",
            (f"- 旧版本已移入：`{inst['backup']}`" if inst.get("backup") else ""),
            (f"- 重名已自动改名：{base} → {final_name}" if inst.get("renamed") else ""),
        ],
    )
    return {"ok": True, "error": "", "raw": raw, "installed": str(installed),
            "backup_dir": str(backup_dir), "preview_actions": preview_actions,
            "variant_infos": variant_infos, "chosen": chosen}


def import_source(
    source: Path | str,
    mods_dir: Path | str | None = None,
    conflict: str = "ask",
    do_repair: bool = True,
    name: str | None = None,
    modules: Sequence[str] | None = None,
    progress: ProgressFn = None,
    keep_work: bool = False,
    duplicate: str = "ask",
    delete_old: Sequence[str] | None = None,
    disable_old: Sequence[str] | None = None,
) -> ImportResult:
    """一键导入：压缩包/文件夹/INI → 解压 → 定位 mod → 查重 → 智能修复 → 安装到 Mods。

    查重（贯彻“一个角色一个 Mod”原则）：
    - duplicate="ask"：若新 Mod 与已安装 Mod 同角色 / 同模型，返回 needs_duplicate=True 与
      duplicate_info（含新 Mod 角色、冲突的已安装 Mod 列表），不安装、不改动任何文件；
    - duplicate="skip"：同上，但直接返回“已暂不导入”；
    - duplicate="replace"：跳过预检，安装成功后按 delete_old 移除旧 Mod（移入 _backups 回收站），
      或按 disable_old 禁用旧 Mod（只改 INI 名、文件保留，可在列表里随时启用切回）；
    - duplicate="off" / "allow"：不做查重，允许同角色多份。
    """
    config.ensure_dirs()
    source = Path(source)
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    md.mkdir(parents=True, exist_ok=True)
    res = ImportResult(source=str(source))
    if not source.exists():
        res.errors.append(f"文件不存在：{source}")
        res.message = "源文件不存在"
        return res
    try:
        importer = _load_module("importer")
    except Exception as exc:
        res.errors.append(f"导入模块不可用：{exc}")
        res.message = "导入模块加载失败"
        return res

    ts = _now()
    token = f"{int(time.time() * 1000) % 100000:05d}"
    work = config.WORK_DIR / f"import_{ts}_{token}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        _emit(progress, "import", f"解压/读取：{source.name}", source.name, 0.02)
        try:
            extracted = Path(importer.extract(source, work))
        except Exception as exc:
            res.errors.append(f"解压失败：{exc}")
            res.message = f"解压失败：{exc}"
            return res
        _emit(progress, "import", "定位 mod 目录…", source.name, 0.08)
        try:
            roots = [Path(r) for r in importer.find_mod_roots(extracted)]
        except Exception as exc:
            res.errors.append(f"定位 mod 失败：{exc}")
            res.message = f"定位 mod 失败：{exc}"
            return res
        if not roots:
            res.errors.append("没有在压缩包/文件夹中找到可用的 mod（未找到活动 .ini）。")
            res.message = "未找到 mod"
            return res

        # 命名
        named: list[tuple[Path, str]] = []
        for r in roots:
            r = r.resolve()
            if len(roots) == 1 and name:
                nm = name
            elif r == extracted.resolve():
                nm = source.stem if source.is_file() else source.name
            else:
                nm = r.name
            named.append((r, _safe_name(nm)))
        # 多版本包：同角色 + 同名前缀 + 括注版本 → 合并成一个 Mod 文件夹（一个文件夹、游戏内切换、只启用一个版本）
        items = _group_plan_items(named)
        for it in items:
            it["dst"] = md / it["name"]
        if conflict == "ask":
            existing = [str(it["dst"]) for it in items if it["dst"].exists()]
            if existing:
                res.needs_conflict = True
                res.conflict_paths = existing
                res.message = "目标 Mods 目录已存在同名 mod，需要选择处理方式"
                res.mod_name = items[0]["name"]
                return res

        # 角色 / 模型查重（同角色已有 Mod → 让用户选择删旧或暂不导入）
        target_names = {it["name"] for it in items}
        dup_exclude = set(target_names) | {str(x) for x in (delete_old or ())} | {str(x) for x in (disable_old or ())}
        if duplicate in ("ask", "skip"):
            try:
                from . import chars as chars_mod
            except Exception:
                chars_mod = None
            if chars_mod is not None:
                seen_dup: set[str] = set()
                dup_matches: list[dict] = []
                new_items: list[dict] = []
                for it in items:
                    nm = it["name"]
                    probe_root = it["variants"][0]["root"] if it["kind"] == "group" else it["root"]
                    info = chars_mod.find_import_duplicates(probe_root, [nm], md, exclude=dup_exclude)
                    new_items.append({
                        "name": nm,
                        "char_label": info.get("char_label", "未识别角色"),
                        "char_id": (info.get("character") or {}).get("char_id"),
                    })
                    for m in info.get("matches", []):
                        if m["name"] in seen_dup:
                            continue
                        seen_dup.add(m["name"])
                        dup_matches.append({**m, "against": nm})
                if dup_matches:
                    dup_matches.sort(key=lambda x: (not x.get("enabled"), x.get("name", "").lower()))
                    res.needs_duplicate = duplicate == "ask"
                    res.duplicate_info = {"new": new_items, "matches": dup_matches}
                    res.mod_name = new_items[0]["name"] if new_items else ""
                    res.message = ("检测到同角色 / 同模型的已安装 Mod，请选择删除旧 Mod 或暂不导入"
                                   if duplicate == "ask" else "已暂不导入（同角色 / 同模型 Mod 已存在）")
                    return res

        results_raw: list[dict] = []
        installed_paths: list[str] = []
        all_actions: list[dict] = []
        all_changed: list[str] = []
        backup_dirs: list[str] = []
        plans_preview: list[dict] = []
        group_notes: list[str] = []

        for idx, it in enumerate(items):
            nm = it["name"]
            if it["kind"] == "group":
                # 多版本包：逐版本修复 → 合并进一个文件夹 → 只启用默认版本 → 安装为一个 Mod
                g = _install_variant_group(it, work, md, ts, source=str(source), do_repair=do_repair,
                                           modules=modules, conflict=conflict, progress=progress,
                                           idx=idx, total=len(items))
                plans_preview.append({"name": nm, "actions": g.get("preview_actions", [])})
                raw = g.get("raw")
                if not g.get("ok") or raw is None:
                    res.errors.append(f"{nm} 安装失败：{g.get('error', '安装失败')}")
                    if raw:
                        results_raw.append(raw)
                    continue
                installed = Path(g["installed"])
                installed_paths.append(str(installed))
                backup_dirs.append(g.get("backup_dir", ""))
                results_raw.append(raw)
                all_actions.extend(raw.get("actions", []))
                all_changed.extend(f"{installed.name}/{f}" for f in raw.get("changed_files", []))
                if raw.get("warnings"):
                    res.warnings.extend(f"[{installed.name}] {w}" for w in raw["warnings"])
                if raw.get("errors"):
                    res.errors.extend(f"[{installed.name}] {e}" for e in raw["errors"])
                vlabels = " / ".join(v["label"] for v in g.get("variant_infos", []))
                group_notes.append(
                    f"「{installed.name}」是同一角色的多版本包（{len(g.get('variant_infos', []))} 个版本：{vlabels}），"
                    f"已合并为一个 Mod，默认启用「{g.get('chosen', '')}」，其余版本已禁用（可用「🔀 切换版本」随时切换）")
                continue
            root = it["root"]
            _emit(progress, "import", f"准备 {nm}（{idx + 1}/{len(items)}）", nm, 0.12 + 0.1 * idx / max(1, len(items)))
            # 文件夹源不在 work 下：复制到 work 再修，避免改动用户原目录
            try:
                root_res = root.resolve()
                work_res = work.resolve()
                under_work = str(root_res).lower().startswith(str(work_res).lower())
            except Exception:
                under_work = False
            if under_work:
                staging = root
            else:
                staging = work / f"stage_{idx}" / nm
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
                shutil.copytree(root, staging, ignore=shutil.ignore_patterns("__pycache__", "Thumbs.db", "desktop.ini"))

            # 先预览（给报告/UI）
            try:
                preview = plan_mod(staging, modules=modules, progress=progress)
            except Exception:
                preview = []
            plans_preview.append({"name": nm, "actions": preview})

            backup_dir = config.BACKUP_ROOT / f"import_{_safe_name(nm)}_{ts}"
            n = 1
            while backup_dir.exists():
                n += 1
                backup_dir = config.BACKUP_ROOT / f"import_{_safe_name(nm)}_{ts}_{n}"
            if do_repair:
                _emit(progress, "import", f"智能修复 {nm}…", nm, 0.3 + 0.35 * idx / max(1, len(items)))
                raw = _run_repair(staging, backup_dir, modules=modules, progress=progress, label=nm)
            else:
                raw = {"ok": True, "mod_name": nm, "mod_root": str(staging), "backup_dir": "", "actions": [],
                       "applied": [], "changed_files": [], "created_files": [], "warnings": [], "errors": [],
                       "before": {}, "after": {}, "duration": 0}
            # 安装
            _emit(progress, "import", f"安装 {nm} 到 Mods…", nm, 0.7 + 0.2 * idx / max(1, len(items)))
            try:
                inst = importer.install_mod(staging, md, name=nm, conflict=conflict)
            except Exception as exc:
                raw.setdefault("errors", []).append(f"安装失败：{exc}")
                inst = {"ok": False, "path": "", "message": str(exc)}
            if not inst.get("ok"):
                res.errors.append(f"{nm} 安装失败：{inst.get('message', '')}")
                results_raw.append(raw)
                continue
            installed = Path(inst["path"])
            installed_paths.append(str(installed))
            final_name = installed.name
            raw["mod_name"] = final_name
            raw["mod_root"] = str(installed)
            # 导入始终写回滚清单：即使 0 修复也能“回滚导入”（撤销导入，Mod 移入 Mods\_backups）
            if not raw.get("backup_dir"):
                raw["backup_dir"] = str(backup_dir)
            _write_manifest(backup_dir, "import", installed, final_name, raw,
                            extra={"source": str(source), "installed": str(installed),
                                   "replaced_backup": inst.get("backup") or ""})
            backup_dirs.append(str(backup_dir))
            raw["report_md"], raw["report_json"] = write_report(
                "导入", final_name, raw,
                extra_lines=[
                    f"- 来源：`{source}`",
                    f"- 安装位置：`{installed}`",
                    (f"- 旧版本已移入：`{inst['backup']}`" if inst.get("backup") else ""),
                    (f"- 重名已自动改名：{nm} → {final_name}" if inst.get("renamed") else ""),
                ],
            )
            results_raw.append(raw)
            all_actions.extend(raw.get("actions", []))
            all_changed.extend(f"{final_name}/{f}" for f in raw.get("changed_files", []))
            if raw.get("warnings"):
                res.warnings.extend(f"[{final_name}] {w}" for w in raw["warnings"])
            if raw.get("errors"):
                res.errors.extend(f"[{final_name}] {e}" for e in raw["errors"])

        # 按用户查重选择：导入成功后移除旧 Mod（移入 _backups，可手动移回）
        deleted_old: list[str] = []
        for old_name in (delete_old or ()):
            old_name = str(old_name)
            if any(Path(ip).name == old_name for ip in installed_paths):
                continue
            dr = delete_mod(old_name, md, reason="导入新 Mod 时按查重结果移除")
            if dr.get("ok"):
                deleted_old.append(old_name)
            else:
                res.warnings.append(f"旧 Mod {old_name} 未移除：{dr.get('message')}")
        res.deleted_old = deleted_old

        # 按用户查重选择：禁用旧 Mod（不删除文件，只停用 INI，玩家可在列表里随时启用切回）
        disabled_old: list[str] = []
        for old_name in (disable_old or ()):
            old_name = str(old_name)
            if old_name in deleted_old or any(Path(ip).name == old_name for ip in installed_paths):
                continue
            dr = disable_mod(old_name, md, reason="导入新 Mod 时按查重结果禁用")
            if dr.get("ok"):
                if dr.get("changed"):
                    disabled_old.append(old_name)
            else:
                res.warnings.append(f"旧 Mod {old_name} 未禁用：{dr.get('message')}")
        res.disabled_old = disabled_old

        res.plans = plans_preview
        res.installed = installed_paths
        res.actions = all_actions
        res.changed_files = all_changed
        res.backup_dir = backup_dirs[0] if backup_dirs else ""
        res.ok = bool(installed_paths) and not res.errors
        if installed_paths:
            res.mod_dir = installed_paths[0]
            try:
                res.mod_name = Path(installed_paths[0]).name
            except Exception:
                pass
            if results_raw:
                res.report_md = results_raw[0].get("report_md", "")
                res.report_json = results_raw[0].get("report_json", "")
        if res.ok:
            fixed = sum(1 for a in all_actions if a.get("applied"))
            warns = sum(1 for a in all_actions if a.get("severity") == "warn" and not a.get("applied"))
            res.message = f"已导入 {len(installed_paths)} 个 mod：自动修复 {fixed} 项" + (f"，{warns} 项需注意" if warns else "")
            if deleted_old:
                res.message += f"；已移除旧 Mod：{', '.join(deleted_old)}"
            if disabled_old:
                res.message += (f"；已禁用旧 Mod：{', '.join(disabled_old)}"
                                "（旧 Mod 文件保留，可在列表里启用它切回）")
            if group_notes:
                res.message += "；" + "；".join(group_notes)
        elif not res.message:
            res.message = res.errors[0] if res.errors else "导入失败"
        _emit(progress, "import", res.message, res.mod_name, 1.0)
        return res
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)


def import_many(
    sources: Sequence[Path | str],
    mods_dir: Path | str | None = None,
    conflict: str = "ask",
    do_repair: bool = True,
    progress: ProgressFn = None,
    duplicate: str = "ask",
    delete_old: Sequence[str] | None = None,
    disable_old: Sequence[str] | None = None,
) -> list[ImportResult]:
    """批量导入多个来源（拖入多个文件/文件夹）。"""
    out: list[ImportResult] = []
    srcs = [Path(s) for s in sources]
    for i, s in enumerate(srcs):
        _emit(progress, "import", f"导入 {s.name}（{i + 1}/{len(srcs)}）", s.name, i / max(1, len(srcs)))
        try:
            r = import_source(s, mods_dir=mods_dir, conflict=conflict, do_repair=do_repair, progress=progress,
                              duplicate=duplicate, delete_old=delete_old, disable_old=disable_old)
        except Exception as exc:
            r = ImportResult(source=str(s), ok=False, message=f"导入异常：{exc}", errors=[str(exc)])
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# UI 用的列表 / 状态 / INI 编辑器辅助
# ---------------------------------------------------------------------------
def list_mods(mods_dir: Path | str | None = None) -> list[dict]:
    """返回 Mods 下 mod 列表（供 UI 展示）。"""
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    out: list[dict] = []
    for p in scanner.list_mod_dirs(md):
        try:
            st = scanner.quick_stats(p)
        except Exception:
            st = {"active_inis": 0, "disabled_inis": 0, "files": 0, "dds": 0, "size_bytes": 0, "size_text": "?"}
        last = None
        try:
            found = latest_backup_for(p)
            if found:
                last = found[1].get("time")
        except Exception:
            pass
        out.append({
            "name": p.name,
            "path": str(p),
            "enabled": st["active_inis"] > 0,
            "stats": st,
            "last_fix": last,
        })
    return out


def ini_editor_load(path: Path | str) -> str:
    return fsutil.read_text(Path(path))


def ini_editor_save(path: Path | str, text: str) -> dict:
    """保存 INI 编辑：先备份原文件到 backups/_ini_editor/<ts>/，再写回（沿用原编码）。"""
    config.ensure_dirs()
    p = Path(path)
    bdir = config.BACKUP_ROOT / "_ini_editor" / _now()
    n = 1
    while bdir.exists():
        n += 1
        bdir = config.BACKUP_ROOT / "_ini_editor" / f"{_now()}_{n}"
    backed: list[str] = []
    if p.is_file():
        bdir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, bdir / p.name)
        backed.append(str(bdir / p.name))
    fsutil.write_text(p, text)
    return {"ok": True, "backup": backed[0] if backed else "", "path": str(p)}


def ini_editor_backups(path: Path | str) -> list[str]:
    p = Path(path)
    root = config.BACKUP_ROOT / "_ini_editor"
    if not root.is_dir():
        return []
    out: list[Path] = []
    for d in sorted(root.iterdir(), reverse=True):
        cand = d / p.name
        if cand.is_file():
            out.append(cand)
    return [str(x) for x in out]


def ini_editor_restore(backup_file: Path | str, target: Path | str) -> dict:
    b = Path(backup_file)
    t = Path(target)
    if not b.is_file():
        return {"ok": False, "message": "备份文件不存在"}
    shutil.copy2(b, t)
    return {"ok": True, "message": f"已恢复 {t.name}"}
