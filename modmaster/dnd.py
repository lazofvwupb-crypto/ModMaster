"""拖拽功能模块（基于 tkinterdnd2；不可用时由界面降级为点击选择）。"""
from __future__ import annotations

import re
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from typing import Any, Callable, List

# 尝试导入 tkinterdnd2
dnd: Any = None
try:
    import tkinterdnd2 as dnd  # type: ignore[no-redef]
    HAS_TKINTER_DND = True
except ImportError:
    dnd = None
    HAS_TKINTER_DND = False


def parse_drop_data(data: str) -> List[str]:
    """解析拖拽数据，提取文件路径（不校验文件是否存在，由调用方处理）。

    支持 Windows / TkDND 的 Tcl 列表格式：
      - 单个路径：``C:\\path\\file.txt``
      - 带空格路径：``{C:\\my folder\\file.txt}``
      - 多个路径：``{C:\\a b\\f1.zip} {C:\\c d\\f2.zip}`` 或 ``C:\\a.zip C:\\b.zip``
    返回路径列表（已去除花括号/引号/首尾空白，保持顺序去重）。
    """
    if not data:
        return []

    text = str(data).strip()
    # 优先按 {…} 分组切分（TkDND 对含空格的路径会加花括号）
    groups = re.findall(r"\{([^{}]*)\}", text)
    if groups:
        raw_items = groups
    else:
        # 没有花括号：可能是单个路径或空格分隔的多个路径
        raw_items = re.findall(r'"[^"]*"|\'[^\']*\'|\S+', text)

    paths: List[str] = []
    seen: set[str] = set()
    for item in raw_items:
        p = item.strip().strip('"').strip("'").strip()
        if not p:
            continue
        # 兼容 file:// 前缀
        if p.lower().startswith("file:///"):
            p = p[8:]
        # 过滤明显不是路径的碎片（如 "invalid data" 之类）
        if not (("\\" in p) or ("/" in p) or re.match(r"^[A-Za-z]:", p)
                or re.search(r"\.[A-Za-z0-9]{2,6}$", p)):
            continue
        if p not in seen:
            seen.add(p)
            paths.append(p)
    return paths


def enable_dnd(widget: tk.Widget, callback: Callable[[List[str]], None]) -> bool:
    """为 tkinter 组件启用拖拽功能。

    Args:
        widget: tkinter 组件（根窗口需为 TkinterDnD.Tk）
        callback: 拖拽完成后的回调函数，参数为文件路径列表

    Returns:
        成功启用返回 True，失败返回 False
    """
    if not HAS_TKINTER_DND or dnd is None:
        return False

    try:
        # 注册拖拽目标
        widget.drop_target_register(dnd.DND_FILES)

        # 绑定拖拽事件
        def on_drop(event):
            try:
                paths = parse_drop_data(event.data)
                if paths:
                    callback(paths)
            except Exception:
                # 忽略解析错误，避免拖拽异常打断界面
                pass

        widget.dnd_bind('<<Drop>>', on_drop)
        return True

    except Exception:
        return False


def is_available() -> bool:
    """检查 tkinterdnd2 是否可用。"""
    return HAS_TKINTER_DND


def create_root() -> tk.Tk:
    """创建支持 DND 的 Tk 根窗口。

    Returns:
        TkinterDnD.Tk 实例
    """
    if not HAS_TKINTER_DND or dnd is None:
        raise RuntimeError("tkinterdnd2 不可用")

    return dnd.Tk()


def install_tkinterdnd() -> bool:
    """尝试安装 tkinterdnd2 到当前解释器环境。

    Returns:
        安装成功返回 True，失败返回 False
    """
    if HAS_TKINTER_DND:
        return True

    try:
        # 尝试 pip 安装
        venv_python = sys.executable
        result = subprocess.run(
            [venv_python, "-m", "pip", "install", "tkinterdnd2"],
            capture_output=True,
            text=True,
        )

        if result.returncode == 0:
            # 重新检查是否安装成功
            try:
                import tkinterdnd2  # noqa: F401
                return True
            except ImportError:
                return False
        else:
            return False

    except Exception:
        return False
