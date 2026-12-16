"""GIMI 加载器顶点上限（VertexLimitRaise）检测 / 扩容 / 超限 Mod 检测。

背景
----
GIMI 自带的 3DMigoto（1.3.16）只认旧的 `VertexLimitRaise` 段写法，把蒙皮缓冲放大到
**8,800,000 字节**（= 220,000 个 40 字节顶点）。而 XXMI v1.8+ 生成的 Mod 用
`override_vertex_count` / `override_byte_stride` 精确声明顶点数——旧 DLL 不认这两个键。

于是顶点数 > 220,000 的 Mod（例如 298,161 顶点的 Odette）在 GIMI 下会：
- 顶点号 ≥ 220,000 的整块部件消失（头饰 / 裙摆 / 飘带 / 鞋……）；
- 跨 220,000 的三角形被拉到原点附近 → 「向中心放射状撕裂」。

本模块：
- `loader_status()` / `patch_loader()` / `restore_loader()`：把 GIMI 的 d3d11.dll 里
  VertexLimitRaise 常量从 8,800,000 改到 15,200,000（380,000 顶点），先备份
  `d3d11.dll.bak-orig-8800000`；可一键恢复。
- `mod_vertex_info(mod_root)` / `oversized_mods()`：看哪些 Mod 顶点数超过 GIMI 旧上限。

以上都是**只读检测 / 显式一键操作**；修复杂志里只在确有超限 Mod 时才自动扩容（有备份）。
"""
from __future__ import annotations

import re
import shutil
import struct
from pathlib import Path

from . import config, scanner

GIMI_LEGACY_LIMIT_BYTES = 8_800_000      # 3DMigoto 1.3.16 VertexLimitRaise 上限
GIMI_RAISED_LIMIT_BYTES = 15_200_000     # SSMT4 文档建议的扩容值（380,000 顶点 × 40B）
GIMI_BYTES_PER_VERTEX = 40
GIMI_LEGACY_VERTEX_LIMIT = GIMI_LEGACY_LIMIT_BYTES // GIMI_BYTES_PER_VERTEX   # 220,000
GIMI_RAISED_VERTEX_LIMIT = GIMI_RAISED_LIMIT_BYTES // GIMI_BYTES_PER_VERTEX   # 380,000
DLL_NAME = "d3d11.dll"
BACKUP_NAME = "d3d11.dll.bak-orig-8800000"
# 写入该常量的指令形态：mov dword ptr [r11], imm32  = 41 c7 03 <imm32>
_IMM_PREFIX = b"\x41\xc7\x03"

_VTXCOUNT_RE = re.compile(r"(?im)^\s*override_vertex_count\s*=\s*(\d+)")
_STRIDE_RE = re.compile(r"(?im)^\s*stride\s*=\s*(\d+)")
_FNAME_RE = re.compile(r"(?im)^\s*filename\s*=\s*(.+?)\s*$")
_SECTION_RE = re.compile(r"(?m)^\s*\[([^\]]+)\]\s*$")


def _gimi_dir(gimi_dir=None) -> Path:
    return Path(gimi_dir) if gimi_dir is not None else Path(config.GIMI_DIR)


def _find_imm(data: bytes, value: int) -> list[int]:
    """返回 value（uint32 小端）在 data 里出现的位置列表。"""
    pat = struct.pack("<I", value)
    out: list[int] = []
    start = 0
    while True:
        i = data.find(pat, start)
        if i < 0:
            return out
        out.append(i)
        start = i + 1


def _target_offsets(offs: list[int], data: bytes) -> list[int]:
    """优先取带 `41 c7 03` 指令前缀的那处（mov [r11], imm32）；没有上下文就全改。"""
    pref = [o for o in offs if o >= len(_IMM_PREFIX) and data[o - len(_IMM_PREFIX):o] == _IMM_PREFIX]
    return pref if pref else list(offs)


def loader_status(gimi_dir=None) -> dict:
    """读取 GIMI 的 d3d11.dll，判断 VertexLimitRaise 上限是 8.8MB（原版）还是 15.2MB（已扩容）。"""
    gd = _gimi_dir(gimi_dir)
    dll = gd / DLL_NAME
    bak = gd / BACKUP_NAME
    out = {
        "path": str(dll),
        "exists": dll.is_file(),
        "state": "missing",
        "limit_bytes": 0,
        "limit_vertices": 0,
        "offset": None,
        "backup_exists": bak.is_file(),
        "backup_path": str(bak),
        "message": "",
    }
    if not dll.is_file():
        out["message"] = f"找不到 GIMI 的 d3d11.dll：{dll}"
        return out
    try:
        data = dll.read_bytes()
    except OSError as exc:
        out["state"] = "error"
        out["message"] = f"读取 d3d11.dll 失败：{exc}"
        return out
    leg = _find_imm(data, GIMI_LEGACY_LIMIT_BYTES)
    rai = _find_imm(data, GIMI_RAISED_LIMIT_BYTES)
    if leg:
        out.update(state="legacy", limit_bytes=GIMI_LEGACY_LIMIT_BYTES,
                   limit_vertices=GIMI_LEGACY_VERTEX_LIMIT,
                   offset=_target_offsets(leg, data)[0])
        out["message"] = ("GIMI 自带 3DMigoto 1.3.16：VertexLimitRaise 上限 8.8MB（220,000 顶点）。"
                          "顶点数超过 220,000 的 Mod 会缺件 / 向中心放射状撕裂；扩容到 15.2MB（380,000 顶点）即可。")
    elif rai:
        out.update(state="raised", limit_bytes=GIMI_RAISED_LIMIT_BYTES,
                   limit_vertices=GIMI_RAISED_VERTEX_LIMIT,
                   offset=_target_offsets(rai, data)[0])
        out["message"] = "GIMI d3d11.dll 已扩容到 15.2MB（380,000 顶点）：顶点数超过 220,000 的 Mod 可正常显示。"
    else:
        out["state"] = "unknown"
        out["message"] = ("无法识别此 d3d11.dll 的顶点上限（可能是新版 GIMI 8.x / XXMI，已原生支持 "
                          "override_vertex_count，无需扩容）。")
    return out


def patch_loader(gimi_dir=None) -> dict:
    """把 GIMI d3d11.dll 的顶点上限从 8.8MB 扩容到 15.2MB（先备份，幂等）。"""
    st = loader_status(gimi_dir)
    if st["state"] in ("missing", "error", "unknown"):
        return {"ok": False, "changed": False, "message": st["message"], "status": st}
    if st["state"] == "raised":
        return {"ok": True, "changed": False, "message": "已是 15.2MB 扩容状态，无需再改。", "status": st}
    dll = Path(st["path"])
    bak = Path(st["backup_path"])
    try:
        if not bak.is_file():
            shutil.copy2(dll, bak)
        raw = dll.read_bytes()
        data = bytearray(raw)
        offs = _target_offsets(_find_imm(raw, GIMI_LEGACY_LIMIT_BYTES), raw)
        if not offs:
            return {"ok": False, "changed": False, "message": "没在 d3d11.dll 里找到 8.8MB 常量，未修改。", "status": st}
        pat = struct.pack("<I", GIMI_RAISED_LIMIT_BYTES)
        for off in offs:
            data[off:off + 4] = pat
        with open(dll, "wb") as f:
            f.write(data)
    except PermissionError as exc:
        return {"ok": False, "changed": False,
                "message": f"d3d11.dll 被占用（游戏正在运行？）：{exc}\n请先退出游戏再重试扩容。", "status": st}
    except OSError as exc:
        return {"ok": False, "changed": False, "message": f"写入 d3d11.dll 失败：{exc}", "status": st}
    new = loader_status(gimi_dir)
    ok = new["state"] == "raised"
    msg = ("已把 GIMI 的顶点上限从 8.8MB（220,000 顶点）扩容到 15.2MB（380,000 顶点）。\n"
           f"原文件已备份为 {BACKUP_NAME}。重启游戏（或重新 F10 重载）后生效。") if ok else "扩容后校验失败，请检查 d3d11.dll。"
    return {"ok": ok, "changed": ok, "message": msg, "status": new, "backup": str(bak)}


def restore_loader(gimi_dir=None) -> dict:
    """把 GIMI d3d11.dll 恢复为原版 8.8MB 上限（优先用备份，没有备份就反向改回常量）。"""
    st = loader_status(gimi_dir)
    if st["state"] == "missing":
        return {"ok": False, "changed": False, "message": st["message"], "status": st}
    if st["state"] == "legacy":
        return {"ok": True, "changed": False, "message": "当前就是原版 8.8MB 上限，无需恢复。", "status": st}
    dll = Path(st["path"])
    bak = Path(st["backup_path"])
    try:
        if bak.is_file():
            shutil.copy2(bak, dll)
        elif st["state"] == "raised":
            raw = dll.read_bytes()
            data = bytearray(raw)
            offs = _target_offsets(_find_imm(raw, GIMI_RAISED_LIMIT_BYTES), raw)
            pat = struct.pack("<I", GIMI_LEGACY_LIMIT_BYTES)
            for off in offs:
                data[off:off + 4] = pat
            with open(dll, "wb") as f:
                f.write(data)
        else:
            return {"ok": False, "changed": False, "message": st["message"], "status": st}
    except PermissionError as exc:
        return {"ok": False, "changed": False,
                "message": f"d3d11.dll 被占用（游戏正在运行？）：{exc}\n请先退出游戏再重试恢复。", "status": st}
    except OSError as exc:
        return {"ok": False, "changed": False, "message": f"恢复 d3d11.dll 失败：{exc}", "status": st}
    new = loader_status(gimi_dir)
    ok = new["state"] == "legacy"
    return {"ok": ok, "changed": ok,
            "message": "已恢复原版 8.8MB 上限（重启游戏后生效）。" if ok else "恢复后校验失败。",
            "status": new, "backup": str(bak)}


# ---------------------------------------------------------------------------
# 超限 Mod 检测
# ---------------------------------------------------------------------------
def _ini_vertex_counts(ini: Path) -> tuple[list[int], list[int]]:
    """返回 (override_vertex_count 列表, 由 Position 缓冲大小/stride 推算的顶点数列表)。"""
    try:
        text = ini.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], []
    over = [int(m.group(1)) for m in _VTXCOUNT_RE.finditer(text)]
    pos: list[int] = []
    sections: list[tuple[str, str]] = []
    cur_name: str | None = None
    cur_lines: list[str] = []
    for line in text.splitlines():
        m = _SECTION_RE.match(line)
        if m:
            if cur_name is not None:
                sections.append((cur_name, "\n".join(cur_lines)))
            cur_name, cur_lines = m.group(1), []
        elif cur_name is not None:
            cur_lines.append(line)
    if cur_name is not None:
        sections.append((cur_name, "\n".join(cur_lines)))
    for name, body in sections:
        low = name.lower()
        if "position" not in low or not low.startswith("resource"):
            continue
        sm = _STRIDE_RE.search(body)
        fm = _FNAME_RE.search(body)
        if not sm or not fm:
            continue
        try:
            stride = int(sm.group(1))
        except ValueError:
            continue
        if stride <= 0:
            continue
        fname = fm.group(1).strip().strip('"')
        cand = ini.parent / fname.replace("\\", "/")
        try:
            if cand.is_file():
                size = cand.stat().st_size
                if size > 0 and size % stride == 0:
                    pos.append(size // stride)
        except OSError:
            pass
    return over, pos


def mod_vertex_info(mod_root) -> dict:
    """看一个 Mod 的顶点数（override_vertex_count 优先，Position 缓冲大小/stride 兜底）。"""
    root = Path(mod_root)
    counts: list[int] = []
    poscounts: list[int] = []
    try:
        inis = scanner.iter_active_inis(root)
    except Exception:
        inis = []
    for ini in inis:
        o, p = _ini_vertex_counts(ini)
        counts.extend(o)
        poscounts.extend(p)
    allv = counts + poscounts
    return {
        "max": max(allv) if allv else 0,
        "counts": sorted(set(allv)),
        "override_counts": sorted(set(counts)),
        "buffer_counts": sorted(set(poscounts)),
    }


def oversized_mods(mods_dir=None) -> list[dict]:
    """返回顶点数超过 GIMI 旧上限（220,000）的 Mod 列表（按顶点数降序）。"""
    md = Path(mods_dir) if mods_dir is not None else Path(config.MODS_DIR)
    out: list[dict] = []
    try:
        mods = scanner.list_mod_dirs(md)
    except Exception:
        return out
    for m in mods:
        try:
            info = mod_vertex_info(m)
        except Exception:
            continue
        mx = int(info.get("max", 0))
        if mx > GIMI_LEGACY_VERTEX_LIMIT:
            out.append({
                "name": m.name,
                "path": str(m),
                "max_vertices": mx,
                "over": mx - GIMI_LEGACY_VERTEX_LIMIT,
            })
    out.sort(key=lambda d: -d["max_vertices"])
    return out
