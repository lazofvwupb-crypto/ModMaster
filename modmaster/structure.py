"""撕裂结构修复：VertexLimitRaise 修复与结构体检。

职责：
1. 修复活动 INI 中缺失/错误的 VertexLimitRaise 顶点计数与 stride（防人物撕裂）
2. 结构体检（仅 warn，不自动改）：资源文件缺失、空资源、Position/Blend 资源缺失、
   stride 异常、draw 顶点数超过 VertexLimitRaise 等

规则：
- STRUCT-VLR: VertexLimitRaise 顶点计数/stride 修复（fix）
- STRUCT-WARN: 结构问题警告（warn，非破坏性）

算法移植自旧工具 gimi_mod_doctor.py（不 import 旧工具）并做稳健化：
- 由 Position 资源（buf 文件大小 / stride）算顶点数，也识别合并 mod 的
  `ResourceXPosition.0/.1` 变体（取最大变体）；
- 只在 override_vertex_count 缺失或过小时修正（已有更大值不动，避免破坏多分支）；
- 跳过 BufferValues 目录与 DISABLED/备份文件。
"""
from __future__ import annotations

import re
from pathlib import Path

from . import scanner
from .fsutil import backup_files, rel_to
from .inifile import IniFile, IniSection, read_ini
from .models import Action

VLR_RE = re.compile(r"^textureoverride(.+?)vertexlimitraise$", re.I)
POS_RE = re.compile(r"^textureoverride(.+?)position$", re.I)
BLEND_RE = re.compile(r"^textureoverride(.+?)blend$", re.I)
TEXCOORD_RE = re.compile(r"^textureoverride(.+?)texcoord$", re.I)
RES_RE = re.compile(r"^resource(.+)$", re.I)
INDEX_BUF_RE = re.compile(r"^\s*([A-Za-z_][\w\-\.]*)\s*=\s*(.*)$")


# ---------------------------------------------------------------------------
# 基础解析
# ---------------------------------------------------------------------------

def _parse_kv(lines: list[str]) -> dict[str, str]:
    """解析节内 key=value（key 小写，取第一次出现；忽略注释行与行内注释）。"""
    out: dict[str, str] = {}
    for line in lines:
        s = line.strip()
        if not s or s.startswith(";") or s.startswith("#") or s.startswith("//"):
            continue
        if ";" in s:
            # 行内注释（值里极少出现分号）
            s = s.split(";", 1)[0].strip()
        if "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip().lower()
        if not k or k in out:
            continue
        out[k] = v.strip()
    return out


def _strip_quotes(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        s = s[1:-1]
    return s.strip()


def _is_active_ini_path(rel: Path) -> bool:
    """跳过 BufferValues 目录下的 INI（保持 3DMigoto 的 buffer 值定义不被当成 mod 结构）。"""
    dirs = [p.lower() for p in rel.parts[:-1]]
    return not any(("buffervalues" in d) or ("buffer values" in d) for d in dirs)


def _load_inis(mod_root: Path) -> list[tuple[Path, IniFile, str]]:
    """读取所有活动 INI，返回 [(绝对路径, IniFile, 相对路径)]。"""
    out: list[tuple[Path, IniFile, str]] = []
    for p in scanner.iter_active_inis(mod_root):
        try:
            rel = p.relative_to(mod_root)
        except ValueError:
            rel = Path(p.name)
        if not _is_active_ini_path(rel):
            continue
        try:
            ini = read_ini(p)
        except Exception:
            continue
        out.append((p, ini, rel.as_posix()))
    return out


def _resolve_filename(value: str, ini_path: Path, mod_root: Path) -> Path | None:
    """解析 Resource 的 filename；动态/内联值返回 None（不检查，避免误报）。"""
    v = _strip_quotes(value).replace("\\", "/")
    if not v or "$" in v or "%" in v or "\n" in v:
        return None
    p = Path(v)
    if p.is_absolute():
        return p
    cand = ini_path.parent / p
    if cand.exists():
        return cand
    # 兜底：相对 mod 根目录
    alt = mod_root / p
    if alt.exists():
        return alt
    return cand


def _position_resource_size(res: dict) -> tuple[int | None, int | None]:
    """返回 (size, stride)；文件不存在或无法计算时对应项为 None。"""
    size = res.get("size")
    stride = res.get("stride")
    if not stride or stride <= 0:
        return size, None
    return size, stride


def _build_resources(ini_path: Path, ini: IniFile, mod_root: Path,
                     global_res: dict[str, dict]) -> dict[str, dict]:
    """收集本 INI 的 Resource 节（同时补进全局表，供跨 INI 引用）。"""
    local: dict[str, dict] = {}
    for sec in ini.sections:
        low = sec.name.strip().lower()
        if not low.startswith("resource"):
            continue
        kv = _parse_kv(sec.body())
        fname = kv.get("filename", "")
        info: dict = {
            "name": sec.name.strip(),
            "filename": fname,
            "path": None,
            "size": None,
            "stride": None,
            "ini_path": ini_path,
        }
        try:
            if kv.get("stride", "").strip():
                info["stride"] = int(kv["stride"].strip(), 0)
            elif kv.get("stride", "").strip():
                info["stride"] = None
        except ValueError:
            info["stride"] = None
        if fname:
            rp = _resolve_filename(fname, ini_path, mod_root)
            if rp is not None:
                info["path"] = rp
                try:
                    if rp.exists():
                        info["size"] = rp.stat().st_size
                except OSError:
                    info["size"] = None
        local[low] = info
        global_res.setdefault(low, info)
    return local


def _lookup_resource(name: str, local: dict[str, dict], global_res: dict[str, dict]) -> dict | None:
    """按名称找 Resource：精确 → 去 `.N` 变体后缀 → 全局表。"""
    key = name.strip().strip('"').lower()
    key = key.replace("\\", "/").split("/")[-1]
    if not key:
        return None
    for k in (key, re.sub(r"\.\d+$", "", key)):
        if k in local:
            return local[k]
        if k in global_res:
            return global_res[k]
    return None


def _pos_buffers_for_prefix(prefix: str, local: dict[str, dict],
                            global_res: dict[str, dict]) -> tuple[int, int, str] | None:
    """按前缀找 Position 资源并计算 (顶点数, stride, 资源名)；无则 None。"""
    pl = prefix.strip().lower()
    best: tuple[int, int, str] | None = None
    # 1) Resource<prefix>Position 或 Resource<prefix>Position.N（取最大变体）
    pat = re.compile(r"^resource" + re.escape(pl) + r"position(?:\.\d+)?$", re.I)
    for k, res in list(local.items()) + list(global_res.items()):
        if not pat.match(k):
            continue
        size = res.get("size")
        stride = res.get("stride")
        if not size or not stride or stride <= 0:
            continue
        cnt = size // stride
        if cnt <= 0:
            continue
        if best is None or cnt > best[0]:
            best = (cnt, stride, res.get("name", k))
    return best


# ---------------------------------------------------------------------------
# 分析（plan / apply 共用）
# ---------------------------------------------------------------------------

def _analyze(mod_root: Path) -> list[dict]:
    """返回条目列表：{'action': Action, 'fix': None | (rel, header_index, needed, stride, section_name)}。"""
    mod_root = Path(mod_root)
    items: list[dict] = []
    inis = _load_inis(mod_root)
    if not inis:
        return items

    global_res: dict[str, dict] = {}
    res_by_ini: dict[str, dict[str, dict]] = {}
    for ini_path, ini, rel in inis:
        res_by_ini[rel] = _build_resources(ini_path, ini, mod_root, global_res)

    def add_warn(rel: str, title: str, detail: str) -> None:
        items.append({
            "action": Action(
                kind="structure", rule="STRUCT-WARN", title=title, detail=detail,
                files=[rel], severity="warn",
            ),
            "fix": None,
        })

    # ---- 1) 资源体检 + Position 前缀映射 ----
    position_by_prefix: dict[str, tuple[int, int, str]] = {}

    for ini_path, ini, rel in inis:
        local = res_by_ini[rel]
        for sec in ini.sections:
            low = sec.name.strip().lower()
            kv = _parse_kv(sec.body())

            # 1a. Resource 引用的文件存在性 / 空文件 / stride 明显异常
            if low.startswith("resource"):
                info = local.get(low)
                if not info:
                    continue
                fname = info.get("filename", "")
                rp = info.get("path")
                if fname and rp is not None:
                    if not rp.exists():
                        add_warn(rel, f"资源文件缺失: {fname}",
                                 f"资源文件缺失: INI {rel} 的 [{sec.name}] 引用了不存在的文件 {fname}")
                    elif info.get("size") == 0:
                        add_warn(rel, f"空资源文件: {fname}",
                                 f"空资源文件: INI {rel} 的 [{sec.name}] 引用的 {fname} 是 0 字节，"
                                 f"可能导致人物变绿/贴图丢失")
                    else:
                        stride = info.get("stride")
                        if low.endswith("position") or "position" in low:
                            if stride is not None and stride != 40:
                                add_warn(rel, f"Position stride 异常: {sec.name}",
                                         f"Position stride 异常: INI {rel} 的 [{sec.name}] stride={stride}，"
                                         f"GIMI 7.2 标准为 40（异常可能导致撕裂/错位）")
                            if stride and info.get("size") and info["size"] % stride != 0:
                                add_warn(rel, f"Position 数据长度与 stride 不匹配: {sec.name}",
                                         f"Position 数据长度与 stride 不匹配: INI {rel} 的 [{sec.name}] "
                                         f"文件大小 {info['size']} 不是 stride {stride} 的整数倍")
                        elif low.endswith("blend") or "blend" in low:
                            if stride is not None and stride != 32:
                                add_warn(rel, f"Blend stride 异常: {sec.name}",
                                         f"Blend stride 异常: INI {rel} 的 [{sec.name}] stride={stride}，"
                                         f"GIMI 标准为 32（异常可能导致骨骼权重错乱）")
                continue

            # 1b. Position 覆盖节：记录 prefix -> (顶点数, stride, 资源名)
            m = POS_RE.match(sec.name.strip())
            if m:
                prefix = m.group(1)
                for key in ("vb0", "vb1", "vb2"):
                    val = kv.get(key, "")
                    if not val:
                        continue
                    rn = val.split()[0].strip().strip('"')
                    rn = rn.replace("\\", "/").split("/")[-1]
                    res = _lookup_resource(rn, local, global_res)
                    if not res:
                        continue
                    size = res.get("size")
                    stride = res.get("stride")
                    if size and stride and stride > 0:
                        cnt = size // stride
                        if cnt > 0:
                            position_by_prefix.setdefault(
                                prefix.strip().lower(), (cnt, stride, res.get("name", rn)))
                            break
                else:
                    # 覆盖节没有绑定可用 Position buffer 时，检查是否存在同名资源
                    if _pos_buffers_for_prefix(prefix, local, global_res) is None:
                        add_warn(rel, f"缺少 Position 资源: {sec.name}",
                                 f"缺少 Position 资源: INI {rel} 的 [{sec.name}] 没有绑定可用的 Position buffer"
                                 f"（找不到 Resource{prefix}Position 或缺失 .buf 文件），可能导致撕裂/错位")

    # ---- 2) VertexLimitRaise 修复判定 + draw 检查 ----
    for ini_path, ini, rel in inis:
        local = res_by_ini[rel]
        # 先收集本 INI 中 draw 命令的顶点数信息，供 VLR 对比
        draws: list[int] = []
        for sec in ini.sections:
            kv = _parse_kv(sec.body())
            for key in ("drawindexed", "draw"):
                val = kv.get(key, "")
                if not val:
                    continue
                first = val.split(",")[0].strip()
                if first.isdigit():
                    draws.append(int(first))
        for sec in ini.sections:
            m = VLR_RE.match(sec.name.strip())
            if not m:
                continue
            if "buffervalues" in sec.name.lower():
                continue
            prefix = m.group(1)
            kv = _parse_kv(sec.body())
            info = position_by_prefix.get(prefix.strip().lower())
            if info is None:
                info = _pos_buffers_for_prefix(prefix, local, global_res)
            if info is None:
                add_warn(rel, f"VertexLimitRaise 无法计算顶点数: {sec.name}",
                         f"INI {rel} 的 [{sec.name}] 找不到对应的 Position 资源，"
                         f"无法计算 override_vertex_count（请检查是否缺失 Position buffer）")
                continue
            needed, stride, res_name = info
            if needed <= 0:
                continue

            cur_count: int | None = None
            cur_stride: int | None = None
            try:
                if kv.get("override_vertex_count", "").strip():
                    cur_count = int(kv["override_vertex_count"].strip(), 0)
            except ValueError:
                cur_count = None
            try:
                if kv.get("override_byte_stride", "").strip():
                    cur_stride = int(kv["override_byte_stride"].strip(), 0)
            except ValueError:
                cur_stride = None

            need_count = cur_count is None or cur_count < needed
            need_stride = cur_stride is None or cur_stride != stride
            if need_count or need_stride:
                acts = []
                if need_count:
                    acts.append(f"override_vertex_count {'缺失' if cur_count is None else f'过小({cur_count})'} -> {needed}")
                if need_stride:
                    acts.append(f"override_byte_stride {'缺失' if cur_stride is None else f'错误({cur_stride})'} -> {stride}")
                detail = (f"INI {rel} 的 [{sec.name}]：" + "；".join(acts) +
                          f"（由 {res_name} 的 {needed} 个顶点 / stride {stride} 计算）")
                items.append({
                    "action": Action(
                        kind="structure", rule="STRUCT-VLR",
                        title="VertexLimitRaise 顶点计数/stride 修复",
                        detail=detail, files=[rel], severity="fix",
                    ),
                    "fix": (rel, sec.header_index, sec.name, needed, stride),
                })

            # draw 顶点数超过 VLR 上限 → 提示（不自动改，因为 draw 是 mod 指令）
            eff_count = max(cur_count or 0, needed)
            if effective_draw_violation(draws, eff_count):
                over = max(draws)
                add_warn(rel, "绘制顶点数超过 VertexLimitRaise",
                         f"INI {rel} 的 draw 命令最多绘制 {over} 个顶点，超过 [{sec.name}] 的 "
                         f"VertexLimitRaise 上限 {eff_count}（可能撕裂，建议核对对应衣装/模型是否匹配）")

    return items


def effective_draw_violation(draws: list[int], vlr_count: int) -> bool:
    """是否存在 draw 顶点数明显超过 VLR 上限（留 1.2 倍容差避免误报）。"""
    if not draws or vlr_count <= 0:
        return False
    return max(draws) > int(vlr_count * 1.2)


def plan(mod_root: Path) -> list[Action]:
    """只读扫描：返回结构问题 Action 列表（无问题返回 []）。"""
    try:
        return [it["action"] for it in _analyze(mod_root)]
    except Exception as e:  # 永不抛出到调用方
        return [Action(kind="structure", rule="STRUCT-WARN", title="结构体检异常",
                       detail=f"结构体检过程中出错（已跳过）：{e}", files=[], severity="warn")]


def _set_directive(lines: list[str], header_index: int, key: str, value: int) -> bool:
    """在指定 section 内设置 key=value；返回是否发生修改。"""
    # 定位节范围
    end = len(lines)
    for i in range(header_index + 1, len(lines)):
        s = lines[i].strip()
        if s.startswith("[") and s.endswith("]"):
            end = i
            break
    body = lines[header_index + 1:end]
    for i, line in enumerate(body):
        s = line.strip()
        if not s or s.startswith(";") or s.startswith("#") or "=" not in s:
            continue
        k = s.split("=", 1)[0].strip().lower()
        if k == key:
            if s.split("=", 1)[1].strip() == str(value):
                return False
            m = re.match(r"^(\s*)", line)
            indent = m.group(1) if m else ""
            body[i] = f"{indent}{key} = {value}"
            lines[header_index + 1:end] = body
            return True
    # 未找到：追加到节内最后一个非空行之后
    pos = len(body)
    while pos > 0 and not body[pos - 1].strip():
        pos -= 1
    body.insert(pos, f"{key} = {value}")
    lines[header_index + 1:end] = body
    return True


def apply(mod_root: Path, backup_dir: Path) -> list[Action]:
    """应用 VertexLimitRaise 修复。改文件前先备份；失败项 applied=False 并带 error。"""
    mod_root = Path(mod_root)
    applied: list[Action] = []
    try:
        items = _analyze(mod_root)
    except Exception as e:
        return [Action(kind="structure", rule="STRUCT-WARN", title="结构修复异常",
                       detail=f"分析阶段出错（未修改任何文件）：{e}", files=[], severity="warn", error=str(e))]

    fix_items = [it for it in items if it["fix"]]
    if not fix_items:
        return []

    rels = sorted({it["fix"][0] for it in fix_items})
    try:
        backup_files(mod_root, backup_dir, rels)
    except Exception as e:
        for it in fix_items:
            a = it["action"]
            a.applied = False
            a.error = f"备份失败，未修改：{e}"
            applied.append(a)
        return applied

    for rel in rels:
        ini_path = mod_root / rel
        targets = [it for it in fix_items if it["fix"][0] == rel]
        try:
            ini = read_ini(ini_path)
            lines = list(ini.lines)
            # 从后往前改，避免插入行影响前面的 header 下标
            changed = False
            # 先校验 header 下标对应节名（文件在 analyze 后被改动时保守跳过）
            valid: list[dict] = []
            for it in sorted(targets, key=lambda x: x["fix"][1], reverse=True):
                _, hidx, sname, needed, stride = it["fix"]
                if hidx >= len(lines):
                    continue
                if lines[hidx].strip().lstrip("[").split("]")[0].strip().lower() != sname.strip().lower():
                    continue
                valid.append(it)
                c1 = _set_directive(lines, hidx, "override_vertex_count", needed)
                c2 = _set_directive(lines, hidx, "override_byte_stride", stride)
                if c1 or c2:
                    changed = True
                    it["action"].applied = True
                else:
                    it["action"].applied = False
            if changed:
                ini.lines = lines
                ini.save()
            for it in targets:
                if it["action"].applied:
                    applied.append(it["action"])
                elif not it["action"].error:
                    it["action"].error = "目标节未找到或无需修改（文件可能已被其他修改改动），未写入"
        except Exception as e:
            for it in targets:
                it["action"].applied = False
                it["action"].error = f"写入失败：{e}"
        # 未成功应用的项按失败记录（带 error，不放进 applied 也可；这里统一清掉 applied 标记）
        for it in targets:
            if not it["action"].applied and it["action"].error:
                applied.append(it["action"])

    # 去重（同一 Action 对象不重复返回）
    seen: set[int] = set()
    out: list[Action] = []
    for a in applied:
        if id(a) in seen:
            continue
        seen.add(id(a))
        out.append(a)
    return out
