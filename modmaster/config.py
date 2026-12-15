"""全局路径与常量配置（项目自包含，不依赖外部目录）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# 项目根目录（ModMaster/）
APP_ROOT = Path(__file__).resolve().parent.parent

# 用户可改的固定路径（也可用环境变量覆盖）
GIMI_DIR = Path(os.environ.get("MODMASTER_GIMI_DIR", r"D:\GenshinPS\GIMI"))
MODS_DIR = Path(os.environ.get("MODMASTER_MODS_DIR", str(GIMI_DIR / "Mods")))
GAME_DIR = Path(os.environ.get("MODMASTER_GAME_DIR", r"D:\GenshinPS\game"))
GAME_EXE = GAME_DIR / "GenshinImpact.exe"
LOADER_EXE = GIMI_DIR / "3DMigoto Loader.exe"
FPS_DIR = Path(os.environ.get("MODMASTER_FPS_DIR", r"D:\GenshinPS\FPSUnlock"))
LAUNCH_SCRIPT = Path(os.environ.get("MODMASTER_LAUNCH_SCRIPT", r"D:\GenshinPS\tools\launch-gimi.ps1"))

# 项目内目录
VENDOR_DIR = APP_ROOT / "vendor"
GIFIX_SCRIPT = VENDOR_DIR / "gifix" / "GIFixVersion72.py"
ORFIX_DIR = VENDOR_DIR / "orfix"
ORFIX_MAIN = ORFIX_DIR / "main.py"
BACKUP_ROOT = APP_ROOT / "backups"
WORK_DIR = APP_ROOT / "work"
REPORT_DIR = APP_ROOT / "reports"

# 运行本应用的 Python（GUI 与子进程共用）
PYTHON_EXE = Path(sys.executable)

# 安装/重名处理时排他目录（Mods 下不属于 mod 的目录）
RESERVED_MOD_DIRS = {"BufferValues", "buffer_values", "_backups", "backups", "__pycache__"}

# 单个 mod 目录最大扫描深度
MAX_WALK_DEPTH = 6


def ensure_dirs() -> None:
    for d in (BACKUP_ROOT, WORK_DIR, REPORT_DIR):
        d.mkdir(parents=True, exist_ok=True)


def settings() -> dict:
    """返回给 UI / 报告用的路径快照。"""
    return {
        "app_root": str(APP_ROOT),
        "gimi_dir": str(GIMI_DIR),
        "mods_dir": str(MODS_DIR),
        "game_exe": str(GAME_EXE),
        "launch_script": str(LAUNCH_SCRIPT),
        "backup_root": str(BACKUP_ROOT),
        "report_dir": str(REPORT_DIR),
        "gifix_script": str(GIFIX_SCRIPT),
        "orfix_main": str(ORFIX_MAIN),
    }
