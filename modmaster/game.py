"""游戏启动与状态检测模块。"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Tuple

from . import config


def is_game_running() -> bool:
    """检测原神是否正在运行。"""
    try:
        # 使用 tasklist 检测进程（兼容中文系统）
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq GenshinImpact.exe", "/NH"],
            capture_output=True,
            text=True,
            encoding='gbk', errors='replace',  # 中文系统输出可能是 GBK
            check=False
        )
        
        # 检查输出是否包含 GenshinImpact.exe
        return "GenshinImpact.exe" in result.stdout
    except Exception:
        # 降级方案：使用 psutil
        try:
            import psutil
            return any(p.name() == "GenshinImpact.exe" for p in psutil.process_iter(['name']))
        except ImportError:
            return False


def is_loader_running() -> bool:
    """检测 3DMigoto Loader 是否正在运行。"""
    try:
        # 使用 tasklist 检测进程
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq 3DMigoto Loader.exe", "/NH"],
            capture_output=True,
            text=True,
            encoding='gbk', errors='replace',
            check=False
        )
        
        return "3DMigoto Loader.exe" in result.stdout
    except Exception:
        # 降级方案：使用 psutil
        try:
            import psutil
            return any(p.name() == "3DMigoto Loader.exe" for p in psutil.process_iter(['name']))
        except ImportError:
            return False


def launch_game() -> Tuple[bool, str]:
    """启动游戏（通过 PowerShell 脚本）。
    
    Returns:
        (成功状态, 消息)
    """
    try:
        # 检查游戏是否已运行
        if is_game_running():
            return False, "游戏已在运行"
        
        # 检查 loader 是否已运行
        if is_loader_running():
            return False, "3DMigoto Loader 已在运行"
        
        # 使用 PowerShell 启动
        script_path = config.LAUNCH_SCRIPT
        if not script_path.exists():
            return False, f"启动脚本不存在: {script_path}"
        
        # 构建 PowerShell 命令
        cmd = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-File", str(script_path)
        ]
        
        # 运行命令
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding='utf-8', errors='replace',
            timeout=120  # 120秒超时
        )
        
        if result.returncode == 0:
            return True, "游戏启动成功"
        else:
            return False, f"启动失败: {result.stderr}"
    
    except subprocess.TimeoutExpired:
        return False, "启动超时（可能正在等待 UAC 确认）"
    except Exception as e:
        return False, f"启动失败: {str(e)}"


def send_reload_key() -> Tuple[bool, str]:
    """向游戏窗口发送 F10 刷新键。
    
    Returns:
        (成功状态, 消息)
    """
    try:
        # 首先检查游戏是否运行
        if not is_game_running():
            return False, "游戏未运行，无法发送刷新键"
        
        # 使用 ctypes 查找窗口
        user32 = ctypes.windll.user32
        
        # 查找标题包含"原神"的窗口
        hwnd = user32.FindWindowW(None, "原神")
        if not hwnd:
            return False, "未找到原神窗口"
        
        # 定义常量
        WM_KEYDOWN = 0x0100
        WM_KEYUP = 0x0101
        VK_F10 = 0x74
        
        # 发送 F10 按下和弹起消息
        user32.PostMessageW(hwnd, WM_KEYDOWN, VK_F10, 0)
        user32.PostMessageW(hwnd, WM_KEYUP, VK_F10, 0)
        
        return True, "已发送刷新键"
    
    except Exception as e:
        return False, f"发送刷新键失败: {str(e)}"


def status() -> dict[str, Any]:
    """获取游戏和 loader 状态。"""
    return {
        "game_running": is_game_running(),
        "loader_running": is_loader_running(),
        "game_pid": _get_game_pid(),
        "mods_dir": str(config.MODS_DIR),
        "game_exe": str(config.GAME_EXE),
        "loader_exe": str(config.LOADER_EXE),
    }


def _get_game_pid() -> int | None:
    """获取原神进程 ID。"""
    try:
        # 使用 tasklist 获取进程信息
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq GenshinImpact.exe", "/V", "/NH"],
            capture_output=True,
            text=True,
            encoding='gbk', errors='replace',
            check=False
        )
        
        # 解析输出获取 PID
        for line in result.stdout.split('\n'):
            if "GenshinImpact.exe" in line:
                parts = line.strip().split()
                if len(parts) >= 2:
                    try:
                        return int(parts[1])
                    except ValueError:
                        continue
        return None
    except Exception:
        # 降级方案：使用 psutil
        try:
            import psutil
            for proc in psutil.process_iter(['pid', 'name']):
                if proc.info['name'] == 'GenshinImpact.exe':
                    return proc.info['pid']
        except ImportError:
            pass
        return None