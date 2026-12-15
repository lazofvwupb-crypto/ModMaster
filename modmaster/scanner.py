"""Mod 目录 / INI 文件发现（供 hashfix、inifixes、pipeline、importer 共用）。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Iterator

from . import config
from .fsutil import human_size, rel_to
from .inifile import is_disabled_name

# 不作为 mod 内容递归扫描的目录名（小写）
SKIP_DIRS = {
    "_backups", "backups", ".git", "__pycache__", "node_modules", ".idea", ".vscode",
    "orfixrepair", "modmaster",
}

# mod 根目录下常见的非 mod 文件后缀
ARCHIVE_EXTS = {".zip", ".7z", ".rar", ".tar", ".gz", ".tgz"}


def _rel_parts(root: Path, path: Path) -> tuple[str, ...]:
    try:
        return path.relative_to(root).parts
    except ValueError:
        return (path.name,)


def is_disabled_rel(root: Path, path: Path) -> bool:
    """文件是否处于禁用状态：文件名/任一目录名以 DISABLED 开头，或常见备份命名。"""
    parts = _rel_parts(root, path)
    for part in parts[:-1]:
        if part.lower().startswith("disabled"):
            return True
    name = path.name
    if name.lower().startswith("disabled"):
        return True
    return is_disabled_name(name)


def walk_files(
    root: Path | str,
    exts: Iterable[str] | None = None,
    include_disabled: bool = False,
    max_depth: int = config.MAX_WALK_DEPTH,
) -> Iterator[Path]:
    """递归遍历 mod 下的文件（跳过缓存/备份/禁用目录，除非 include_disabled）。"""
    root = Path(root)
    ext_set = {e.lower() for e in exts} if exts else None
    root_parts = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        cur = Path(dirpath)
        depth = len(cur.parts) - root_parts
        # 原地裁剪目录
        kept: list[str] = []
        for d in dirnames:
            low = d.lower()
            if low in SKIP_DIRS:
                continue
            if not include_disabled and low.startswith("disabled"):
                continue
            kept.append(d)
        dirnames[:] = kept
        if depth >= max_depth:
            dirnames[:] = []
        for fn in filenames:
            p = cur / fn
            if not include_disabled and is_disabled_rel(root, p):
                continue
            if ext_set is not None and p.suffix.lower() not in ext_set:
                continue
            yield p


def iter_active_inis(root: Path | str) -> list[Path]:
    """mod 当前会被 3DMigoto 加载的 INI（活动 INI），按路径排序。"""
    root = Path(root)
    return sorted(walk_files(root, exts={".ini"}, include_disabled=False))


def iter_all_inis(root: Path | str) -> list[Path]:
    """包含 DISABLED / 备份在内的全部 .ini。"""
    root = Path(root)
    return sorted(walk_files(root, exts={".ini"}, include_disabled=True))


def iter_disabled_inis(root: Path | str) -> list[Path]:
    active = set(iter_active_inis(root))
    return [p for p in iter_all_inis(root) if p not in active]


def has_active_ini(root: Path | str) -> bool:
    return bool(iter_active_inis(root))


def quick_stats(root: Path | str) -> dict:
    """轻量统计：活动 INI 数、被禁 INI 数、总大小、贴图数。"""
    root = Path(root)
    total = 0
    files = 0
    dds = 0
    for p in walk_files(root, include_disabled=True):
        try:
            sz = p.stat().st_size
        except OSError:
            continue
        total += sz
        files += 1
        if p.suffix.lower() == ".dds":
            dds += 1
    return {
        "active_inis": len(iter_active_inis(root)),
        "disabled_inis": len(iter_disabled_inis(root)),
        "files": files,
        "dds": dds,
        "size_bytes": total,
        "size_text": human_size(total),
    }


def list_mod_dirs(mods_dir: Path | str | None = None) -> list[Path]:
    """列出 Mods 下的顶层 mod 目录（排除保留目录与空壳）。"""
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    if not md.is_dir():
        return []
    out: list[Path] = []
    for p in sorted(md.iterdir(), key=lambda x: x.name.lower()):
        if not p.is_dir():
            continue
        if p.name in config.RESERVED_MOD_DIRS or p.name.startswith("."):
            continue
        out.append(p)
    return out


def find_mod_root(candidate: Path | str) -> Path | None:
    """在解压出来的目录里定位真正的 mod 根（含活动 INI 的目录）。

    规则：
    - candidate 本身若含活动 INI，且没有唯一子目录更深，则返回 candidate；
    - 否则向下寻找“最浅的、含活动 INI 的目录”；
    - 顶层只有一个包裹目录时返回该包裹目录（保持 mod 内部相对路径不变）。
    """
    c = Path(candidate)
    if c.is_file():
        c = c.parent
    if not c.is_dir():
        return None
    if has_active_ini(c):
        return c
    best: Path | None = None
    best_depth = 99
    for p in c.rglob("*.ini"):
        try:
            rel = p.relative_to(c)
        except ValueError:
            continue
        if len(rel.parts) > config.MAX_WALK_DEPTH:
            continue
        if is_disabled_rel(c, p):
            continue
        dir_ = p.parent
        depth = len(dir_.relative_to(c).parts)
        if depth < best_depth:
            best_depth = depth
            best = dir_
    return best
