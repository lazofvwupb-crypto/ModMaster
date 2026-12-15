"""文件读写与备份的小工具（统一编码/路径处理）。"""
from __future__ import annotations

import codecs
import os
import shutil
from pathlib import Path
from typing import Iterable

# 读 INI 时尝试的编码顺序：中文旧 mod 常见 GBK
_TEXT_ENCODINGS = ("utf-8", "gbk", "latin-1")


def decode_text(data: bytes) -> tuple[str, str]:
    """把字节解码为文本，返回 (text, encoding)。尽量保留 BOM 语义。"""
    # 只有真正带 BOM 时才用 utf-8-sig；否则 UTF-8 会被误报为 utf-8-sig，
    # 写回时反而多出一个 BOM（破坏原文件字节，且其他工具按 GBK 读会失败）。
    if data.startswith(codecs.BOM_UTF8):
        try:
            return data.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass
    for enc in _TEXT_ENCODINGS:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace"), "latin-1"


def read_text(path: Path | str) -> str:
    """读取文本文件（自动识别 UTF-8/GBK），不修改换行。"""
    data = Path(path).read_bytes()
    text, _ = decode_text(data)
    return text


def write_text(path: Path | str, text: str, encoding: str | None = None) -> None:
    """写回文本，沿用原文件编码和换行（默认 UTF-8）。"""
    p = Path(path)
    enc = encoding
    if enc is None:
        if p.exists():
            _, enc = decode_text(p.read_bytes())
        else:
            enc = "utf-8"
    if enc == "utf-8-sig":
        data = text.encode("utf-8-sig")
    else:
        try:
            data = text.encode(enc)
        except (UnicodeEncodeError, LookupError):
            data = text.encode("utf-8")
    p.write_bytes(data)


def rel_to(path: Path | str, root: Path | str) -> str:
    """返回相对 root 的路径（/ 分隔），失败时返回原路径字符串。"""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except Exception:
        return str(path).replace("\\", "/")


def backup_files(mod_root: Path | str, backup_dir: Path | str, rel_paths: Iterable[str]) -> list[str]:
    """在修改前把 mod_root 下的相对路径文件复制到 backup_dir（保留目录结构）。

    返回实际备份的相对路径列表（不存在的文件跳过）。重复调用不会覆盖已有备份，
    以保证 backup_dir 里保存的是“修改前”的原始内容。
    """
    root = Path(mod_root)
    bdir = Path(backup_dir)
    backed: list[str] = []
    for rel in rel_paths:
        rel = str(rel).replace("\\", "/").lstrip("/")
        if not rel or ".." in rel.split("/"):
            continue
        src = root / rel
        if not src.is_file():
            continue
        dst = bdir / rel
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            backed.append(rel)
    return backed


def restore_backup(backup_dir: Path | str, mod_root: Path | str) -> list[str]:
    """把 backup_dir 中所有文件还原回 mod_root，返回还原的相对路径列表。"""
    bdir = Path(backup_dir)
    root = Path(mod_root)
    restored: list[str] = []
    if not bdir.is_dir():
        return restored
    for src in bdir.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(bdir)
        if rel.as_posix() == "manifest.json":  # 备份清单不是 mod 文件，不能还原进 mod 目录
            continue
        if rel.parts and rel.parts[0] == "_orfix_meta":  # ORFix 审计产物，不属于 mod 内容
            continue
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        restored.append(rel.as_posix())
    return restored


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} GB"


def same_file_content(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False
