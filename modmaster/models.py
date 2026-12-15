"""跨模块共享的数据结构（修复动作 / 报告）。"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Action:
    """一条修复/发现项。

    kind:     "hash"（哈希修复） | "structure"（撕裂/顶点结构修复） | "inifix"（INI 智能编辑） | "orfix"（ORFix/材质/变绿修复）
    rule:     规则短号，如 "HASH-7.2" / "STRUCT-VLR" / "TEX-SLOT" / "INI-DUP" / "ORFIX-MAT"
    severity: "fix"（可自动修复/已修复） | "warn"（无法自动修复，需人工关注） | "info"（提示）
    applied:  apply() 返回时 True 表示已落盘；False 表示仅计划/失败
    files:    相对 mod 根目录的路径（统一用 / 分隔）
    """
    kind: str
    rule: str
    title: str
    detail: str = ""
    files: list[str] = field(default_factory=list)
    severity: str = "fix"
    applied: bool = False
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ImportResult:
    ok: bool = False
    message: str = ""
    mod_name: str = ""
    mod_dir: str = ""
    source: str = ""
    installed: list[str] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    changed_files: list[str] = field(default_factory=list)
    backup_dir: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # UI 交互用：目标重名时返回 needs_conflict=True 与冲突路径
    needs_conflict: bool = False
    conflict_paths: list[str] = field(default_factory=list)
    # UI 交互用：导入前查重发现同角色 / 同模型时返回 needs_duplicate=True 与详情
    needs_duplicate: bool = False
    duplicate_info: dict = field(default_factory=dict)
    deleted_old: list[str] = field(default_factory=list)  # 查重后移除的旧 Mod（移入 _backups）
    disabled_old: list[str] = field(default_factory=list)  # 查重后禁用的旧 Mod（文件保留，可随时启用切回）
    plans: list[dict] = field(default_factory=list)  # 导入前预览（未安装/修复时）
    report_md: str = ""     # 最近生成的修复报告（Markdown 文件路径）
    report_json: str = ""   # 最近生成的修复报告（JSON 文件路径）

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
