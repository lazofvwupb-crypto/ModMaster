"""Mod 导入核心模块（供 pipeline.import_source 调用）。"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from . import config
from .fsutil import human_size
from .inifile import is_disabled_name
from .scanner import has_active_ini, iter_active_inis, SKIP_DIRS


def extract(source: Path, work_dir: Path) -> Path:
    """解压压缩包到 work_dir/import_<ts>/ 子目录并返回该目录。
    
    支持 .zip（内置）、.7z/.rar（需系统工具）、目录（直接返回）。
    zip 中文文件名处理：cp437→gbk 失败则保留原样。
    防止 zip-slip 越界，跳过 __MACOSX、._*、Thumbs.db。
    """
    work_dir = Path(work_dir)
    timestamp = int(time.time())
    extract_dir = work_dir / f"import_{timestamp}"
    extract_dir.mkdir(parents=True, exist_ok=True)
    
    if source.is_dir():
        # 目录直接返回
        return source
    
    if source.suffix.lower() == ".zip":
        # 处理 zip 文件
        with zipfile.ZipFile(source, 'r') as zf:
            for member in zf.infolist():
                # 跳过不需要的文件和目录
                if member.filename.startswith('__MACOSX/') or \
                   member.filename.startswith('._') or \
                   member.filename.lower() == 'thumbs.db':
                    continue
                
                # 处理中文文件名
                try:
                    filename = member.filename.encode('cp437').decode('gbk')
                except (UnicodeDecodeError, UnicodeEncodeError):
                    filename = member.filename
                
                # 防止 zip-slip 越界
                target_path = extract_dir / filename
                if not target_path.resolve().is_relative_to(extract_dir.resolve()):
                    raise RuntimeError(f"Zip-slip 尝试越界: {filename}")
                
                if member.is_dir():
                    target_path.mkdir(parents=True, exist_ok=True)
                else:
                    # 确保父目录存在
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as source_file, open(target_path, 'wb') as target_file:
                        shutil.copyfileobj(source_file, target_file)
    
    elif source.suffix.lower() in (".7z", ".rar"):
        # 检查是否有 7z
        seven_zip = shutil.which("7z")
        if not seven_zip:
            # 尝试使用 tar
            if source.suffix.lower() == ".tar" or source.name.endswith((".tar.gz", ".tar.bz2")):
                import tarfile
                try:
                    with tarfile.open(source, 'r:*') as tf:
                        tf.extractall(extract_dir)
                except Exception as e:
                    raise RuntimeError(f"tar 解压失败: {e}")
            else:
                raise RuntimeError("不支持 .7z/.rar：请安装 7-Zip 或把压缩包转为 .zip")
        else:
            # 使用 7z
            try:
                subprocess.run([seven_zip, 'x', str(source), f'-o{extract_dir}'], 
                             check=True, capture_output=True)
            except subprocess.CalledProcessError as e:
                raise RuntimeError(f"7z 解压失败: {e.stderr.decode()}")
    
    else:
        # 单文件处理
        if source.suffix.lower() in ('.ini', '.txt', '.json', '.xml'):
            # 文本文件直接复制
            shutil.copy2(source, extract_dir)
        else:
            # 其他文件也复制
            shutil.copy2(source, extract_dir)
    
    return extract_dir


def find_mod_roots(extracted: Path) -> list[Path]:
    """找出压缩包中所有"最浅的、含活动 INI 的目录"且互不嵌套。
    
    策略：
    1. 若顶层有活动 INI，返回顶层目录
    2. 否则找出所有含活动 INI 的子目录
    3. 若只有一个含活动 INI 的子目录，返回该子目录
    4. 若有多个含活动 INI 的子目录且互不嵌套，返回所有子目录
    5. 若有嵌套关系，只返回最浅层的
    """
    if extracted.is_file():
        extracted = extracted.parent
    
    # 检查顶层（仅直接位于顶层，不递归）是否有活动 INI。
    # 注意：不能直接用递归版 has_active_ini，否则「zip 内单层 TestMod/xxx.ini」
    # 会把解压根目录误当 mod 根，安装后出现 Mods/TestMod/TestMod 双层嵌套。
    if any(p.parent == extracted for p in iter_active_inis(extracted)):
        return [extracted]
    
    # 找出所有含活动 INI 的目录
    mod_dirs = []
    for ini_path in iter_active_inis(extracted):
        mod_dir = ini_path.parent
        # 跳过已知的系统/临时目录
        if mod_dir.name in SKIP_DIRS:
            continue
        
        # 检查是否已经是 mod_dirs 的子目录
        is_nested = False
        for existing in mod_dirs:
            if mod_dir.is_relative_to(existing):
                is_nested = True
                break
        if not is_nested:
            mod_dirs.append(mod_dir)
    
    # 如果只有一个 mod 目录，返回它
    if len(mod_dirs) == 1:
        return mod_dirs
    
    # 如果有多个，返回所有（确保互不嵌套）
    final_dirs = []
    for mod_dir in mod_dirs:
        is_parent = False
        for other in mod_dirs:
            if mod_dir != other and mod_dir.is_relative_to(other):
                is_parent = True
                break
        if not is_parent:
            final_dirs.append(mod_dir)
    
    return final_dirs


def sanitize_mod_name(name: str) -> str:
    """清理 mod 名称，移除非法字符并限制长度。"""
    # 移除非法字符
    illegal_chars = '<>:"/\\|?*'
    for char in illegal_chars:
        name = name.replace(char, '')
    
    # 移除首尾空格和点
    name = name.strip().strip('.')
    
    # 限制长度
    if len(name) > 60:
        name = name[:57] + '...'
    
    # 如果为空，返回默认名称
    if not name:
        name = "Mod"
    
    return name


def unique_mod_name(mods_dir: Path, base: str) -> str:
    """生成唯一的 mod 名称，处理重名情况。"""
    mods_dir = Path(mods_dir)
    if not (mods_dir / base).exists():
        return base
    
    counter = 2
    while True:
        new_name = f"{base}_{counter}"
        if not (mods_dir / new_name).exists():
            return new_name
        counter += 1


def install_mod(src_mod_root: Path, mods_dir: Path, name: str | None = None, 
                conflict: str = "ask") -> dict[str, Any]:
    """把 mod 安装到 Mods 目录。
    
    Args:
        src_mod_root: 源 mod 根目录
        mods_dir: Mods 目录
        name: 自定义名称（None 则自动生成）
        conflict: 冲突处理方式："ask"|"replace"|"skip"|"rename"
    
    Returns:
        {"ok": bool, "path": str, "backup": str|None, "renamed": str|None, "message": str}
    """
    mods_dir = Path(mods_dir)
    src_mod_root = Path(src_mod_root)
    
    # 生成 mod 名称
    if name is None:
        name = src_mod_root.name
    name = sanitize_mod_name(name)
    
    # 处理重名
    target_path = mods_dir / name
    backup_path = None
    renamed = None
    
    if target_path.exists():
        if conflict == "ask":
            return {
                "ok": False,
                "path": str(target_path),
                "backup": None,
                "renamed": None,
                "message": f"Mod '{name}' 已存在，需要处理冲突",
                "needs_conflict": True,
                "existing": str(target_path)
            }
        
        elif conflict == "replace":
            # 创建备份
            timestamp = int(time.time())
            backup_name = f"{name}_{timestamp}"
            backup_path = mods_dir / "_backups" / backup_name
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target_path), str(backup_path))
        
        elif conflict == "rename":
            name = unique_mod_name(mods_dir, name)
            target_path = mods_dir / name
            renamed = name
        
        elif conflict == "skip":
            return {
                "ok": False,
                "path": str(target_path),
                "backup": None,
                "renamed": None,
                "message": f"Mod '{name}' 已存在，已跳过"
            }
    
    # 确保目标目录存在
    target_path.parent.mkdir(parents=True, exist_ok=True)
    
    # 复制 mod
    try:
        # 同盘用 move，不同盘用 copy
        if target_path.parent.resolve().drive == src_mod_root.resolve().drive:
            shutil.move(str(src_mod_root), str(target_path))
        else:
            shutil.copytree(str(src_mod_root), str(target_path), dirs_exist_ok=False)
        
        return {
            "ok": True,
            "path": str(target_path),
            "backup": str(backup_path) if backup_path else None,
            "renamed": renamed,
            "message": f"Mod '{name}' 安装成功"
        }
    
    except Exception as e:
        # 清理部分安装的内容
        if target_path.exists():
            if target_path.is_dir():
                shutil.rmtree(target_path)
            else:
                target_path.unlink()
        
        return {
            "ok": False,
            "path": str(target_path),
            "backup": str(backup_path) if backup_path else None,
            "renamed": renamed,
            "message": f"安装失败: {str(e)}"
        }


def _rename_retry(src: Path, dst: Path, tries: int = 4, delay: float = 0.12) -> None:
    """Windows 上 INI 改名偶尔被杀软/索引器短暂占用（WinError 32），带短重试。"""
    import time
    last: Exception | None = None
    for i in range(tries):
        try:
            src.rename(dst)
            return
        except PermissionError as e:
            last = e
            time.sleep(delay * (i + 1))
    if last is not None:
        raise last


def set_enabled(mod_root: Path, enabled: bool) -> dict[str, Any]:
    """启用/禁用 mod。
    
    禁用：把活动 INI 改名为 DISABLED_<原名>，记录清单到 .modmaster_enabled.json
    启用：按清单恢复原名，或扫描 DISABLED*/备份 INI 去掉前缀
    """
    mod_root = Path(mod_root)
    manifest_file = mod_root / ".modmaster_enabled.json"
    changed = []

    def _strip_disabled(name: str) -> str:
        """去掉 DISABLED_ / DISABLED 前缀（大小写不敏感），返回恢复后的文件名。"""
        low = name.lower()
        if low.startswith("disabled_"):
            return name[9:]
        if low.startswith("disabled"):
            return name[8:]
        return name

    def _restore_one(ini_path: Path) -> None:
        new_name = _strip_disabled(ini_path.name)
        if new_name == ini_path.name:
            return
        target = mod_root / new_name
        counter = 1
        while target.exists():
            target = mod_root / f"{Path(new_name).stem}_{counter}{Path(new_name).suffix}"
            counter += 1
        _rename_retry(ini_path, target)
        changed.append(str(ini_path.relative_to(mod_root)))
    
    if enabled:
        # 启用：先检查清单
        if manifest_file.exists():
            try:
                import json
                with open(manifest_file, 'r', encoding='utf-8') as f:
                    manifest = json.load(f)
                
                for rel_path in manifest:
                    ini_path = mod_root / rel_path
                    if not ini_path.exists():
                        # 兼容旧清单：清单记录的是禁用前的相对路径
                        base = Path(rel_path).name
                        for cand in (mod_root / Path(rel_path).with_name(f"DISABLED_{base}"),
                                     mod_root / Path(rel_path).with_name(f"DISABLED{base}")):
                            if cand.exists():
                                ini_path = cand
                                break
                        else:
                            continue
                    _restore_one(ini_path)
                
                # 删除清单
                manifest_file.unlink()
                
            except Exception as e:
                return {
                    "ok": False,
                    "changed": [],
                    "message": f"启用失败: {str(e)}"
                }
        else:
            # 无清单，扫描 DISABLED 前缀的 INI（iter_active_inis 会跳过它们，必须用 include_disabled）
            from .scanner import iter_disabled_inis
            for ini_path in iter_disabled_inis(mod_root):
                low = ini_path.name.lower()
                if not low.startswith("disabled"):
                    continue
                if any(bad in low for bad in ["_backup", "backup", ".bak"]):
                    continue
                _restore_one(ini_path)
    
    else:
        # 禁用：把活动 INI 改名为 DISABLED_<原名>
        active_inis = iter_active_inis(mod_root)
        if not active_inis:
            return {
                "ok": True,
                "changed": [],
                "message": "该 mod 已禁用或没有活动 INI"
            }
        
        manifest_data = []
        for ini_path in active_inis:
            rel_path = str(ini_path.relative_to(mod_root))
            new_name = f"DISABLED_{ini_path.name}"
            
            # 避免重名
            counter = 1
            while (mod_root / new_name).exists():
                new_name = f"DISABLED_{counter}_{ini_path.name}"
                counter += 1
            
            _rename_retry(ini_path, mod_root / new_name)
            changed.append(rel_path)
            manifest_data.append(str((mod_root / new_name).relative_to(mod_root)))
        
        # 保存清单
        try:
            import json
            with open(manifest_file, 'w', encoding='utf-8') as f:
                json.dump(manifest_data, f, indent=2)
        except Exception as e:
            return {
                "ok": False,
                "changed": changed,
                "message": f"禁用部分成功，但保存清单失败: {str(e)}"
            }
    
    return {
        "ok": True,
        "changed": changed,
        "message": f"Mod {'启用' if enabled else '禁用'}成功"
    }


def list_installed(mods_dir: Path) -> list[dict[str, Any]]:
    """列出已安装的 mod 信息。"""
    mods_dir = Path(mods_dir)
    if not mods_dir.is_dir():
        return []
    
    result = []
    for mod_dir in mods_dir.iterdir():
        if not mod_dir.is_dir() or mod_dir.name in config.RESERVED_MOD_DIRS:
            continue
        
        try:
            stats = quick_stats(mod_dir)
            result.append({
                "name": mod_dir.name,
                "path": str(mod_dir),
                "active_inis": stats["active_inis"],
                "disabled_inis": stats["disabled_inis"],
                "size_bytes": stats["size_bytes"],
                "size_text": stats["size_text"],
                "enabled": stats["active_inis"] > 0
            })
        except Exception as e:
            # 忽略单个 mod 的错误
            continue
    
    return result


def quick_stats(root: Path) -> dict:
    """轻量统计：活动 INI 数、被禁 INI 数、总大小。"""
    from .scanner import iter_active_inis, iter_disabled_inis
    
    total_size = 0
    for p in root.rglob("*"):
        if p.is_file():
            try:
                total_size += p.stat().st_size
            except OSError:
                continue
    
    return {
        "active_inis": len(iter_active_inis(root)),
        "disabled_inis": len(iter_disabled_inis(root)),
        "size_bytes": total_size,
        "size_text": human_size(total_size),
    }
