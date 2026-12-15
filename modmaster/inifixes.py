"""INI 智能编辑：防变绿/防冲突/旧写法规范化。

职责：
1. 同 mod 多活动 INI 冲突处理（智能分层检测）
2. 旧版贴图槽位规范化（ps-t0=Diffuse/ps-t1=NormalMap → 7.2 约定 ps-t0=NormalMap、ps-t1=Diffuse，
   并补 `run = CommandList\\global\\ORFix\\ORFix`），这是"人物变绿"的高置信度修复
3. 高置信度路径混用修复（filename/include 值内混用 / 与 \\ 时统一为 /）
4. 空/损坏 INI、重复 section、旧 ShaderRegex/AGMG 覆盖等检测与提示
5. 旧版贴图槽位缺少 ORFix / NNFix 调用时自动补上（Genshin 6.1+ 贴图槽位变更后的必需行，
   没有它旧 mod 的角色会变绿/材质错位；face 段按官方说明不补）

规则：
- INI-DUP: 多 INI 冲突/重复处理
- TEX-SLOT: 贴图槽位规范化
- ORFIX-MISS: 缺少 ORFix / NNFix 调用（旧槽位 → 自动补 NNFix / 新槽位缺 ORFix → 补 ORFix）
- TEX-OLD: 旧 AGMG / ShaderRegex 覆盖提示
- PATH-FIX: 路径混用修复
- INI-CLEAN: INI 清理/提示
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import scanner
from .fsutil import backup_files, read_text, rel_to
from .inifile import KEYVAL_RE, read_ini
from .models import Action

# ps-tN = ResourceXxx.0  [; 注释]
_PS_T_RE = re.compile(r"^(\s*)(\$?ps-t(\d+))(\s*=\s*)(\S+)(.*)$", re.IGNORECASE)
# 材质贴图槽只到 ps-t9；ps-t69/TexFx、ps-t70 outline 等是高编号的效应/辅助槽位，
# 不能用它们判断「材质绑定之后有没有 ORFix」（否则会把已有 ORFix 的段落误判为缺少）。
_MATERIAL_SLOT_MAX = 9
# filename = ... / include = ...
_PATH_KEY_RE = re.compile(r"^(\s*)(filename|include)(\s*=\s*)(.*)$", re.IGNORECASE)
_ORFIX_RUN_RE = re.compile(r"run\s*=\s*commandlist\\global\\orfix\\(?:orfix|nnfix)", re.IGNORECASE)
_OLD_SHADER_RE = re.compile(r"shaderregex|\bAGMG\b", re.IGNORECASE)
ORFIX_RUN_LINE = "run = CommandList\\global\\ORFix\\ORFix"
NNFIX_RUN_LINE = "run = CommandList\\global\\ORFix\\NNFix"
_GIMI_SETTEX_RE = re.compile(r"run\s*=\s*commandlist\\gimi\\settextures", re.IGNORECASE)
_DRAW_LINE_RE = re.compile(r"^\s*(drawindexed|drawindexedinstanced|draw)\b", re.IGNORECASE | re.MULTILINE)
_LIBRARY_STEMS = {"orfix", "orfixapi", "region", "offset", "buffervalues"}
_ORFIX_NAMESPACE_RE = re.compile(r"^\s*namespace\s*=\s*global\\orfix\s*$", re.IGNORECASE | re.MULTILINE)
_ORFIX_LIB_DECL_RE = re.compile(r"^\s*namespace\s*=", re.IGNORECASE | re.MULTILINE)
_IF_HEAD_RE = re.compile(r"^\s*if\b", re.IGNORECASE)
_ELSEIF_HEAD_RE = re.compile(r"^\s*else\s+if\b", re.IGNORECASE)
_ELSE_HEAD_RE = re.compile(r"^\s*else\b", re.IGNORECASE)
_ENDIF_HEAD_RE = re.compile(r"^\s*endif\b", re.IGNORECASE)
_RUN_ANY_RE = re.compile(r"^\s*run\s*=\s*\S", re.IGNORECASE)
_IB_BIND_RE = re.compile(r"^\s*(?:ib|vb0|vb1)\s*=", re.IGNORECASE | re.MULTILINE)


# ---------------------------------------------------------------------------
# 对外：plan / apply
# ---------------------------------------------------------------------------
def plan(mod_root: Path) -> list[Action]:
    """只读扫描：返回需要处理的 INI 问题（不修改任何文件）。"""
    actions: list[Action] = []
    active_inis = scanner.iter_active_inis(mod_root)

    _check_ini_conflicts(mod_root, active_inis, actions)
    _check_old_texture_bindings(mod_root, active_inis, actions)
    _check_orfix_missing(mod_root, active_inis, actions)
    _check_path_issues(mod_root, active_inis, actions)
    _check_ini_issues(mod_root, active_inis, actions)
    return actions


def apply(mod_root: Path, backup_dir: Path) -> list[Action]:
    """应用 INI 修复。先备份再修改，返回实际已修复的 action。"""
    plan_actions = plan(mod_root)
    applied_actions: list[Action] = []

    # 1) 只备份 fix 动作涉及的文件（先去重）
    files_to_backup: list[str] = []
    seen: set[str] = set()
    for action in plan_actions:
        if action.severity != "fix" or not action.files:
            continue
        for f in action.files:
            if f not in seen:
                seen.add(f)
                files_to_backup.append(f)
    for action in plan_actions:
        if action.severity == "warn" and action.rule == "INI-DUP":
            for f in action.files:
                if f not in seen and (mod_root / f).is_file():
                    seen.add(f)
                    files_to_backup.append(f)
    if files_to_backup:
        try:
            backup_files(mod_root, backup_dir, files_to_backup)
        except Exception:
            # 备份失败不阻塞，但记录到 action.error
            for a in plan_actions:
                if a.severity == "fix":
                    a.error = "备份失败，未执行修改"
            return [a for a in plan_actions if a.severity == "warn"]

    # 2) 逐项应用 fix
    for action in plan_actions:
        if action.severity != "fix" or not action.files:
            continue
        ini_path = mod_root / action.files[0]
        if not ini_path.is_file():
            action.error = "目标文件不存在"
            continue
        try:
            ini = read_ini(ini_path)
            if action.rule == "INI-DUP":
                _disable_duplicate_ini(ini_path, action, mod_root)
                action.applied = True
            elif action.rule == "TEX-SLOT":
                if _fix_texture_slots(ini, ini_path, action):
                    action.applied = True
                else:
                    action.error = "未找到可规范化的旧版槽位绑定"
            elif action.rule in ("ORFIX-MISS", "ORFIX-DUP"):
                if _fix_orfix_missing(ini, ini_path, action):
                    action.applied = True
                else:
                    action.error = "未找到可补 ORFix / NNFix 的绘制段"
            elif action.rule == "PATH-FIX":
                if _fix_path_mixing(ini, ini_path, action):
                    action.applied = True
                else:
                    action.error = "未找到需修复的路径值"
            elif action.rule == "INI-CLEAN":
                if _clean_ini(ini, ini_path, action):
                    action.applied = True
            if action.applied:
                applied_actions.append(action)
        except Exception as exc:  # 单项失败不影响其他项/其他模块
            action.error = f"{type(exc).__name__}: {exc}"

    # 3) 把本次未修复但需要用户注意的 warn 也带出去（pipeline 会汇总到报告）
    for action in plan_actions:
        if action.severity == "warn" and action not in applied_actions:
            applied_actions.append(action)
    return applied_actions


# ---------------------------------------------------------------------------
# 1. 多 INI 冲突 / 重复
# ---------------------------------------------------------------------------
def _check_ini_conflicts(mod_root: Path, active_inis: List[Path], actions: List[Action]) -> None:
    """检查同 mod 多活动 INI 冲突（智能分层检测）。"""
    hash_to_inis: Dict[str, List[Tuple[Path, Dict]]] = {}

    for ini_path in active_inis:
        ini = read_ini(ini_path)
        for section in ini.sections:
            if not section.name.lower().startswith("textureoverride"):
                continue
            kv_pairs = _parse_section_kv(section.body())
            hash_val = kv_pairs.get("hash", "").strip().lower()
            if not hash_val:
                continue
            is_draw_binding = _is_draw_binding_section(section, ini)
            has_switching = _has_switching_logic(ini)
            hash_to_inis.setdefault(hash_val, []).append((ini_path, {
                "section": section,
                "is_draw_binding": is_draw_binding,
                "has_switching": has_switching,
                "section_name": section.name,
            }))

    for hash_val, ini_data_list in hash_to_inis.items():
        # 同一 INI 内多个 section 共用 hash（头/身体/装饰）是正常写法，不算多 INI 冲突
        unique_inis = {p for p, _ in ini_data_list}
        if len(unique_inis) <= 1:
            continue

        draw_binding_inis = [(p, d) for p, d in ini_data_list if d["is_draw_binding"]]
        if len({p for p, _ in draw_binding_inis}) <= 1:
            continue  # 只有一个或没有绘制级绑定 INI，可能是功能分层

        has_switching = any(d["has_switching"] for _, d in ini_data_list)
        if has_switching:
            actions.append(Action(
                kind="inifix",
                rule="INI-DUP",
                title=f"多 INI 使用相同 hash {hash_val}（可能的功能分层）",
                detail=f"检测到多个 INI 使用 hash {hash_val}，但包含切换逻辑，可能是作者有意设计；如出现模型错乱可只保留一个启用",
                files=[rel_to(p, mod_root) for p, _ in ini_data_list],
                severity="warn",
            ))
            continue

        # 无切换逻辑：内容完全相同的视为重复，保留主 INI（优先命名含 main/merged/主名），禁用其余
        ordered = sorted(draw_binding_inis, key=lambda item: _main_ini_rank(item[0]))
        main_ini = ordered[0][0]
        main_content = _norm_text(read_text(main_ini))
        duplicates: list[Path] = []
        others: list[Path] = []
        for ini_path, _ in ordered[1:]:
            if ini_path == main_ini:
                continue
            if _norm_text(read_text(ini_path)) == main_content:
                duplicates.append(ini_path)
            else:
                others.append(ini_path)

        if duplicates:
            for dup_ini in duplicates:
                actions.append(Action(
                    kind="inifix",
                    rule="INI-DUP",
                    title="重复 INI 检测到",
                    detail=f"INI {dup_ini.name} 与主 INI {main_ini.name} 内容重复，将被禁用（改名 DISABLED_ 前缀，可回滚/启用）",
                    files=[rel_to(dup_ini, mod_root)],
                    severity="fix",
                ))
        if others:
            actions.append(Action(
                kind="inifix",
                rule="INI-DUP",
                title=f"多 INI 抢同一模型 hash {hash_val}",
                detail=(
                    f"{main_ini.name} 与 {', '.join(p.name for p in others)} 内容不同但都绑定绘制级 "
                    f"hash {hash_val}，同时启用可能互相覆盖导致人物撕裂/错乱；建议只保留一个启用"
                ),
                files=[rel_to(main_ini, mod_root)] + [rel_to(p, mod_root) for p in others],
                severity="warn",
            ))


def _norm_text(text: str) -> str:
    return text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n").strip()


def _main_ini_rank(path: Path) -> Tuple[int, int, str]:
    """主 INI 排序键：越靠前越优先保留。"""
    low = path.stem.lower()
    if low in ("main", "merged", "mod", "default"):
        rank = 0
    elif low in ("help", "hotkey", "readme", "key", "keys", "settings", "config"):
        rank = 3
    else:
        rank = 1
    # 越短越像主 INI
    return (rank, -len(path.name), low)


_DRAW_KEYWORDS = ("vb0", "vb1", "ib", "draw=", "drawindexed=", "handling = skip")


def _is_draw_binding_section(section, ini) -> bool:
    """判断 section 是否是“绘制级绑定”（真正参与渲染 vbo/ib/贴图）。

    两种常见写法都要覆盖：
    - 绘制指令直接内联在 TextureOverride section 里（vb0 = ... / draw = ...）
    - TextureOverride 里 `run = CommandListX`，绘制指令在被引用的 CommandList section 里
    """
    body = "\n".join(section.body())
    low = body.lower()
    for keyword in _DRAW_KEYWORDS:
        if keyword in low:
            return True
    if "match_first_index" in low and any(k in low for k in ("ps-t0", "ps-t1", "ps-t2", "ib")):
        return True
    for m in re.finditer(r"^\s*run\s*=\s*(commandlist\S+)\s*$", body, re.IGNORECASE | re.MULTILINE):
        target = m.group(1).strip().lower()
        for sec in ini.sections:
            if sec.name.lower() != target:
                continue
            sec_low = "\n".join(sec.body()).lower()
            if any(k in sec_low for k in _DRAW_KEYWORDS):
                return True
            if "match_first_index" in sec_low and any(k in sec_low for k in ("ps-t0", "ps-t1", "ps-t2", "ib")):
                return True
    return False


def _has_switching_logic(ini) -> bool:
    """检查 INI 是否包含切换逻辑（KeySwap / condition / $变量）。"""
    for section in ini.sections:
        if "keyswap" in section.name.lower():
            return True
        body = "\n".join(section.body())
        if "condition" in body or "$swapvar" in body or "$active" in body:
            return True
    return False


def _parse_section_kv(lines: List[str]) -> Dict[str, str]:
    kv_pairs: Dict[str, str] = {}
    for line in lines:
        s = line.strip()
        if not s or s.startswith(";") or s.startswith("#"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
            kv_pairs[key.strip().lower()] = value.strip()
    return kv_pairs


# ---------------------------------------------------------------------------
# 2. 旧版贴图槽位
# ---------------------------------------------------------------------------
def _slot_lines(ini, section) -> Dict[str, Tuple[int, str, str]]:
    """收集 section 内 ps-tN 赋值：slot -> (行号, 资源名, 缩进)。"""
    out: Dict[str, Tuple[int, str, str]] = {}
    for idx in range(section.header_index + 1, min(section.end_index, len(ini.lines))):
        ln = ini.lines[idx]
        s = ln.strip()
        if not s or s.startswith(";") or s.startswith("#"):
            continue
        m = _PS_T_RE.match(ln)
        if not m:
            continue
        slot = m.group(3)
        if slot not in out:
            out[slot] = (idx, m.group(5), m.group(1))
    return out


def _is_legacy_slots(slots: Dict[str, Tuple[int, str, str]]) -> bool:
    """旧版约定：ps-t0 指向 Diffuse，ps-t1 指向 NormalMap。"""
    if "0" not in slots or "1" not in slots:
        return False
    r0 = slots["0"][1].lower()
    r1 = slots["1"][1].lower()
    return ("diffuse" in r0) and ("normal" in r1)


def _check_old_texture_bindings(mod_root: Path, active_inis: List[Path], actions: List[Action]) -> None:
    """检查旧版贴图槽位绑定 / 缺少 LightMap 槽位。"""
    for ini_path in active_inis:
        ini = read_ini(ini_path)
        rel = rel_to(ini_path, mod_root)
        for section in ini.sections:
            if "commandlist" not in section.name.lower():
                continue
            slots = _slot_lines(ini, section)
            if _is_legacy_slots(slots):
                body = "\n".join(ini.lines[section.header_index + 1:section.end_index])
                has_orfix = bool(_ORFIX_RUN_RE.search(body))
                r0 = slots["0"][1]
                r1 = slots["1"][1]
                detail = (
                    f"{section.name} 旧版槽位 ps-t0={r0}（漫反射）、ps-t1={r1}（法线）；"
                    f"将规范化为 7.2 约定 ps-t0=NormalMap、ps-t1=Diffuse"
                    + ("" if has_orfix else "，并补 run = CommandList\\global\\ORFix\\ORFix")
                    + "（防人物变绿）"
                )
                actions.append(Action(
                    kind="inifix",
                    rule="TEX-SLOT",
                    title="旧版贴图槽位绑定 → 规范化为 7.2 约定",
                    detail=detail,
                    files=[rel],
                    severity="fix",
                ))
            # 新槽位（t0=NormalMap,t1=Diffuse）引用了 LightMap 却没绑到 ps-t2 → 只提示
            allslots = _all_slot_lines(ini, section)
            if _orfix_layout(allslots) == "ORFix":
                t2 = [r.lower() for _, s, r, _ in allslots if s == "2"]
                has_lm = any("lightmap" in r.lower() for _, _, r, _ in allslots)
                if has_lm and not any("lightmap" in r for r in t2):
                    actions.append(Action(
                        kind="inifix",
                        rule="TEX-SLOT",
                        title="缺少 LightMap 槽位",
                        detail=f"{ini_path.name} 的 {section.name} 引用了 LightMap 但未绑定到 ps-t2 槽位，可能导致光照异常（需人工确认）",
                        files=[rel],
                        severity="warn",
                    ))


# ---------------------------------------------------------------------------
# 2.5 缺少 ORFix / NNFix 调用（旧槽位 / 新槽位缺 ORFix）
# ---------------------------------------------------------------------------
def _orfix_library_available(mod_root: Path) -> bool:
    """Mods 目录下是否存在带 `namespace = global\\ORFix` 的全局库（如 BufferValues/ORFix.ini）。

    查找顺序：mod_root 的父目录（正常扫描/修复时即 Mods 目录），及本应用配置的真实 Mods 目录
    （导入 staging 位于 work/ 下时，父目录是临时目录，但安装后仍会落到真实 Mods，全局库以真实 Mods 为准）。
    """
    dirs: list[Path] = [Path(mod_root).parent]
    try:
        from . import config  # 延迟导入，避免循环依赖
        # 仅当 mod_root 位于本应用的 work/ 暂存区（导入 staging）时，才回退到真实 Mods 目录；
        # 其它位置（如测试用的临时 Mods 目录）只认自己的父目录，避免误判全局库存在。
        try:
            under_app = str(Path(mod_root).resolve()).lower().startswith(str(Path(config.APP_ROOT).resolve()).lower())
        except OSError:
            under_app = False
        real = Path(config.MODS_DIR)
        if under_app and real not in dirs:
            dirs.append(real)
    except Exception:
        pass
    seen: set[Path] = set()
    for mods_dir in dirs:
        try:
            if not mods_dir.is_dir():
                continue
        except OSError:
            continue
        candidates = list(mods_dir.glob("*/ORFix.ini")) + list(mods_dir.glob("*/*/ORFix.ini"))
        for p in candidates:
            try:
                key = p.resolve()
            except OSError:
                key = p
            if key in seen:
                continue
            seen.add(key)
            try:
                txt = read_text(p)
            except Exception:
                continue
            if "commandlistorfix" in txt.lower() or _ORFIX_NAMESPACE_RE.search(txt):
                return True
    return False


def _is_library_ini(ini_path: Path, ini) -> bool:
    """跳过 ORFix 全局库 / 区域/偏移库自身（避免往库里加 run 行）。"""
    if ini_path.stem.lower() in _LIBRARY_STEMS:
        return True
    if _ORFIX_LIB_DECL_RE.search(ini.text):
        return True
    low = ini.text.lower()
    if "commandlistorfix" in low or "commandlistnnfix" in low:
        return True
    return False


def _orfix_layout(allslots: List[Tuple[int, str, str, str]]) -> Optional[str]:
    """判断贴图槽位布局，返回应补的调用 "ORFix" / "NNFix"；无需处理返回 None。

    - 旧版交换写法 ps-t0=Diffuse / ps-t1=NormalMap → 交给 TEX-SLOT 交换并补 ORFix，这里不处理
    - 旧版无 NormalMap：ps-t0=Diffuse / ps-t1=LightMap → 补 NNFix（Genshin 6.1+ 必需）
    - 新版：ps-t0=NormalMap / ps-t1=Diffuse → 缺 ORFix 时补 ORFix
    """
    t0 = [r.lower() for _, s, r, _ in allslots if s == "0"]
    t1 = [r.lower() for _, s, r, _ in allslots if s == "1"]
    t2 = [r.lower() for _, s, r, _ in allslots if s == "2"]
    if not t0 or not t1:
        return None
    if all("diffuse" in r for r in t0) and all("normal" in r for r in t1):
        return None
    if any("normal" in r for r in t0):
        if all(("diffuse" in r) or ("normal" in r) for r in t1):
            return "ORFix"
        return None
    if all("diffuse" in r for r in t0) and all("lightmap" in r for r in t1):
        if any("normal" in r for r in t2):
            return None  # 法线在 t2 的旧写法，不自动判断
        return "NNFix"
    return None


def _is_face_section(section) -> bool:
    return "face" in section.name.lower()


def _fixed_command_list_refs(ini) -> set:
    r"""已被带 ORFix / NNFix / SetTextures 的 section 通过 `run = CommandListXxx` 调用的 CommandList 名（小写）。

    例如 `[TextureOverrideXxxHead]` 里已经写了 `run = CommandList\global\ORFix\NNFix`，
    它调用的 `[CommandListXxxHead]` 就不该再补一遍：ORFix 的引用槽位是按当前绑定读取的，
    连续调用两次会把 Diffuse / LightMap 再对调一次，等于白修。
    """
    names: set = set()
    for sec in ini.sections:
        body = "\n".join(ini.lines[sec.header_index + 1:min(sec.end_index, len(ini.lines))])
        if not (_ORFIX_RUN_RE.search(body) or _GIMI_SETTEX_RE.search(body)):
            continue
        for m in re.finditer(r"run\s*=\s*commandlist([A-Za-z0-9_]+)", body, re.IGNORECASE):
            names.add(m.group(1).lower())
    return names


def _section_units(ini, section) -> List[Tuple[str, int, int]]:
    """把 section 拆成顶层单元：(kind, start, end) 半开区间。

    - ("branch", start, end)：一个顶层 if / else if / else 分支；分支体为 start+1 .. end-1
      （start 是分支头行，end 是下一个分支头或 endif 行；end 为 section 末尾时分支体同）。
    - ("flat", start, end)：分支之外的顶层连续行；内容为 start .. end-1。
    嵌套 if（深度 > 1）的 else/endif 不切分单元，只做深度计数。
    """
    end = min(section.end_index, len(ini.lines))
    units: List[Tuple[str, int, int]] = []
    depth = 0
    cur_branch: Optional[list] = None
    cur_flat: Optional[list] = None

    def _close_branch(up_to: int) -> None:
        nonlocal cur_branch
        if cur_branch is not None:
            units.append(("branch", cur_branch[0], up_to))
            cur_branch = None

    def _close_flat(up_to: int) -> None:
        nonlocal cur_flat
        if cur_flat is not None:
            units.append(("flat", cur_flat[0], up_to))
            cur_flat = None

    i = section.header_index + 1
    while i < end:
        raw = ini.lines[i]
        st = raw.strip()
        if not st or st.startswith(";") or st.startswith("#"):
            i += 1
            continue
        if _ENDIF_HEAD_RE.match(st):
            if depth > 0:
                depth -= 1
            if depth == 0 and cur_branch is not None:
                _close_branch(i)
            i += 1
            continue
        if _ELSEIF_HEAD_RE.match(st) or _ELSE_HEAD_RE.match(st):
            if depth == 1 and cur_branch is not None:
                _close_branch(i)
                cur_branch = [i]
            i += 1
            continue
        if _IF_HEAD_RE.match(st):
            if depth == 0:
                _close_flat(i)
                cur_branch = [i]
            depth += 1
            i += 1
            continue
        if depth == 0:
            _close_branch(i)
            if cur_flat is None:
                cur_flat = [i]
        i += 1
    if depth > 0:
        _close_branch(end)
    _close_flat(end)
    return units


def _unit_orfix_action(ini, start: int, end: int) -> Optional[Tuple[str, int, str, bool]]:
    """判断一个分支/顶层单元对 ORFix 的需求。

    只把**材质槽位** ps-t0..ps-t9 当作「绑定」；ps-t69（TexFx）/ ps-t70（outline）等高编号
    效应槽位不参与判断——否则像 `ps-t1=Diffuse; run ORFix; ps-t69=TexFx; run TexFx; draw`
    这种本来已经调用了 ORFix 的段落会被误判成「最后一个 ps-t 之后没有 ORFix」而重复补一条。

    返回 None（单元内没有材质 ps-t 绑定，无需处理），或：
      ("covered", -1, "", False)：最后一个材质 ps-t 之后已经有 ORFix / NNFix；
      ("insert", 行号, 缩进, has_action)：需要在 行号 前插入；has_action 表示之后是否紧跟
      绘制/其它 run（True：必须就地插在动作前；False：纯绑定分支，可被 section 末尾的 ORFix 覆盖）。
    """
    last_bind = None
    for idx in range(start, end):
        raw = ini.lines[idx]
        st = raw.strip()
        if not st or st.startswith(";") or st.startswith("#"):
            continue
        m = _PS_T_RE.match(raw)
        if m and int(m.group(3)) <= _MATERIAL_SLOT_MAX:
            last_bind = idx
    if last_bind is None:
        return None
    for idx in range(last_bind + 1, end):
        raw = ini.lines[idx]
        st = raw.strip()
        if not st or st.startswith(";") or st.startswith("#"):
            continue
        if _ORFIX_RUN_RE.search(raw):
            return ("covered", -1, "", False)
        if _DRAW_LINE_RE.match(raw) or _RUN_ANY_RE.match(raw):
            indent = raw[:len(raw) - len(raw.lstrip())]
            return ("insert", idx, indent, True)
    raw = ini.lines[last_bind]
    indent = raw[:len(raw) - len(raw.lstrip())]
    return ("insert", last_bind + 1, indent, False)


def _orfix_duplicate_lines(ini, section) -> List[int]:
    """找同一绑定组里「连续/重复」的 ORFix / NNFix 调用，返回需移除的多余行号（保留第一条）。

    重复判定：两条 ORFix/NNFix 之间只有空行/注释/非材质绑定（如 ps-t69 TexFx、ib= 等），
    没有 if/else/endif、没有 draw、也没有其它 run —— 这样连续调用会把已经重排好的槽位
    再当成新布局读一遍，造成颜色错位（整身发黄/发绿）。嵌套分支各自带 ORFix 是正常写法，
    分支头会切断分组，不会被误判。
    """
    start = section.header_index + 1
    end = min(section.end_index, len(ini.lines))
    pending = None  # 当前绑定组里已见到的第一条 ORFix 行号
    dups: List[int] = []
    for idx in range(start, end):
        raw = ini.lines[idx]
        st = raw.strip()
        if not st or st.startswith(";") or st.startswith("#"):
            continue
        if _ORFIX_RUN_RE.search(raw):
            if pending is not None:
                dups.append(idx)
            else:
                pending = idx
            continue
        if (
            _DRAW_LINE_RE.match(raw)
            or _RUN_ANY_RE.match(raw)
            or _IF_HEAD_RE.match(st)
            or _ELSEIF_HEAD_RE.match(st)
            or _ELSE_HEAD_RE.match(st)
            or _ENDIF_HEAD_RE.match(st)
        ):
            pending = None
            continue
        m = _PS_T_RE.match(raw)
        if m and int(m.group(3)) <= _MATERIAL_SLOT_MAX:
            pending = None  # 新的材质绑定 → 之前的 ORFix 覆盖不到它
    return dups


def _orfix_plan_section(ini, section, kind: str) -> Tuple[List[Tuple[int, str]], List[int]]:
    """计算一个 section 的 ORFix 插入/删除计划，返回 (inserts, removals)。

    inserts: [(行号, 完整行文本)]，位置基于当前 ini.lines；
    removals: 需要删除的多余顶层 ORFix 行号（分支内已逐分支补、顶层尾巴反而会二次调用时）。

    单分支结构保持原行为（在 draw 之前插）；多分支按「每个分支各自补」：
    分支只绑定不绘制时允许沿用 section 末尾的尾巴（如 Klee / fnn / Dress 型）；
    分支内自行绘制或调用其它 CommandList 时必须在分支内就地补（Nahida / Barbara 型），
    并把顶层尾巴删掉，避免画完再对调一次槽位。
    """
    run_line = NNFIX_RUN_LINE if kind == "NNFix" else ORFIX_RUN_LINE
    units = _section_units(ini, section)
    has_branch = any(k == "branch" for k, _s, _e in units)
    top_orfix: List[int] = []
    if has_branch:
        for k, s, e in units:
            if k != "flat":
                continue
            for idx in range(s, e):
                if _ORFIX_RUN_RE.search(ini.lines[idx]):
                    top_orfix.append(idx)
    branch_units: List[Tuple[str, int, str, bool]] = []
    flat_need: List[Tuple[int, str]] = []
    for k, s, e in units:
        act = _unit_orfix_action(ini, s, e)
        if act is None:
            continue
        status, idx, indent, has_action = act
        if k == "branch":
            branch_units.append(act)
        elif status == "insert":
            flat_need.append((idx, indent + run_line))
    # 分支都只绑定不绘制 + 顶层已有 ORFix 尾巴 → 现状等价可用，保持不动
    tail_ok = (
        bool(top_orfix)
        and not flat_need
        and all(a[0] == "insert" and not a[3] for a in branch_units)
    )
    if tail_ok:
        return [], []
    need = list(flat_need)
    for status, idx, indent, _ha in branch_units:
        if status == "insert":
            need.append((idx, indent + run_line))
    removals = list(top_orfix) if has_branch else []
    need.sort(key=lambda x: x[0])
    return need, removals


def _orfix_plan_for_section(ini, section) -> Optional[dict]:
    """单个 section 的 ORFix / NNFix 修复计划；None 表示无需处理。

    返回 {"kind": "ORFix"|"NNFix", "inserts": [(行号, 文本)], "removals": [行号]}。
    """
    if _is_face_section(section):
        return None  # 官方说明：face 段绝不能加 ORFix/NNFix（会变白脸）
    end = min(section.end_index, len(ini.lines))
    body = "\n".join(ini.lines[section.header_index + 1:end])
    if _GIMI_SETTEX_RE.search(body):
        return None  # 已由 GIMI SetTextures 负责贴图
    name_low = section.name.lower()
    has_ib = bool(_IB_BIND_RE.search(body))
    if "commandlist" in name_low:
        short = name_low[len("commandlist"):] if name_low.startswith("commandlist") else ""
        if short and short in _fixed_command_list_refs(ini):
            return None  # 调用它的 TextureOverride 里已经补过 ORFix / NNFix，避免重复调用
        if not has_ib and not _DRAW_LINE_RE.search(body):
            return None
    elif not _DRAW_LINE_RE.search(body):
        # 旧式「内联覆盖只绑定、由游戏原 draw 出图」：只在没有其它 run 调用时处理
        # （带 run = CommandList\TexFx\... 之类外部 CommandList 的效应节不碰）
        if not has_ib:
            return None
        foreign = [
            ln for ln in body.splitlines()
            if _RUN_ANY_RE.match(ln)
            and not _ORFIX_RUN_RE.search(ln)
            and not _GIMI_SETTEX_RE.search(ln)
        ]
        if foreign:
            return None
    kind = _orfix_layout(_all_slot_lines(ini, section))
    if not kind:
        return None
    inserts, removals = _orfix_plan_section(ini, section, kind)
    dups = _orfix_duplicate_lines(ini, section)
    removals = sorted(set(removals) | set(dups))
    if not inserts and not removals:
        return None
    return {"kind": kind, "inserts": inserts, "removals": removals, "duplicates": dups}


def _check_orfix_missing(mod_root: Path, active_inis: List[Path], actions: List[Action]) -> None:
    """检测旧版贴图槽位/新槽位缺少 ORFix / NNFix 调用（7.2 人物变绿的最常见原因）。"""
    if not _orfix_library_available(mod_root):
        actions.append(Action(
            kind="inifix",
            rule="ORFIX-MISS",
            title="缺少 ORFix 全局库，无法自动补 ORFix / NNFix 调用",
            detail=(
                "未在 Mods 下找到带 `namespace = global\\ORFix` 的全局库（通常是 BufferValues/ORFix.ini）。"
                "旧版槽位 Mod 在 7.2 下会贴图错位/变绿，需要先安装 ORFix 全局库；本次跳过自动补全"
            ),
            files=[],
            severity="warn",
        ))
        return
    for ini_path in active_inis:
        try:
            ini = read_ini(ini_path)
        except Exception:
            continue
        if _is_library_ini(ini_path, ini):
            continue
        rel = rel_to(ini_path, mod_root)
        for section in ini.sections:
            plan_info = _orfix_plan_for_section(ini, section)
            if not plan_info:
                continue
            kind = plan_info["kind"]
            line = NNFIX_RUN_LINE if kind == "NNFix" else ORFIX_RUN_LINE
            layout_desc = (
                "旧版无 NormalMap 槽位（ps-t0=Diffuse / ps-t1=LightMap）"
                if kind == "NNFix" else
                "新版槽位（ps-t0=NormalMap / ps-t1=Diffuse）"
            )
            if plan_info.get("duplicates") and not plan_info["inserts"]:
                action = Action(
                    kind="inifix",
                    rule="ORFIX-DUP",
                    title=f"{section.name} 重复调用 ORFix/NNFix → 移除多余调用",
                    detail=(
                        f"{ini_path.name} 的 {section.name} 同一绑定组里 ORFix/NNFix 被连续调用了不止一次"
                        f"（典型情形：绑定里夹着 TexFx 的 ps-t69 等非材质槽位，被误判为缺少 ORFix 后又补了一条）。"
                        f"连续调用会把已经重排好的槽位再当成新布局读一遍，颜色错位（整身发黄/发绿）；"
                        f"将移除多余的调用（保留第一条，幂等）"
                    ),
                    files=[rel],
                    severity="fix",
                )
            else:
                action = Action(
                    kind="inifix",
                    rule="ORFIX-MISS",
                    title=f"{section.name} 缺少 ORFix 调用 → 补 {kind}",
                    detail=(
                        f"{ini_path.name} 的 {section.name} 使用{layout_desc}，但没有 `run = CommandList\\global\\ORFix\\{kind}`。"
                        f"Genshin 6.1+ 贴图槽位变更后必须调用 ORFix/NNFix 才能正确对应槽位，否则角色会变绿/材质错位；"
                        f"将补 `{line}`（多分支段落会逐分支补全；face 段不补，幂等）"
                    ),
                    files=[rel],
                    severity="fix",
                )
            action.section = section.name  # 供 apply 定位到具体 section
            actions.append(action)


def _fix_orfix_missing(ini, ini_path: Path, action: Action) -> bool:
    """给 action 指向的 section 按分支级计划补 ORFix / NNFix，并清理多余顶层尾巴。"""
    section_name = getattr(action, "section", "")
    target = None
    for sec in ini.sections:
        if sec.name.lower() == section_name.lower():
            target = sec
            break
    if target is None:
        return False
    plan_info = _orfix_plan_for_section(ini, target)
    if not plan_info:
        return False
    inserts = plan_info["inserts"]
    removals = plan_info["removals"]
    if not inserts and not removals:
        return False
    ops: List[Tuple[int, str, str]] = [(idx, "del", "") for idx in removals]
    ops.extend((idx, "ins", text) for idx, text in inserts)
    for idx, op, text in sorted(ops, key=lambda x: x[0], reverse=True):
        if op == "del":
            if idx < len(ini.lines) and _ORFIX_RUN_RE.search(ini.lines[idx]):
                del ini.lines[idx]
        else:
            ini.lines.insert(idx, text)
    ini.save()
    return True


def _all_slot_lines(ini, section) -> List[Tuple[int, str, str, str]]:
    """section 内所有 ps-tN 赋值（保留重复项，支持 if/else 多分支）。"""
    out: List[Tuple[int, str, str, str]] = []
    for idx in range(section.header_index + 1, min(section.end_index, len(ini.lines))):
        ln = ini.lines[idx]
        s = ln.strip()
        if not s or s.startswith(";") or s.startswith("#"):
            continue
        m = _PS_T_RE.match(ln)
        if m:
            out.append((idx, m.group(3), m.group(5), m.group(1)))
    return out


def _fix_texture_slots(ini, ini_path: Path, action: Action) -> bool:
    """把旧版 ps-t0=Diffuse / ps-t1=NormalMap 交换为 7.2 约定，并补 ORFix run 行。"""
    changed = False
    # 倒序处理，插入行不会影响前面 section 的行号
    for section in reversed(ini.sections):
        if "commandlist" not in section.name.lower():
            continue
        allslots = _all_slot_lines(ini, section)
        t0 = [x for x in allslots if x[1] == "0"]
        t1 = [x for x in allslots if x[1] == "1"]
        if not t0 or not t1:
            continue
        # 多个分支时：要求全部 t0 都是 Diffuse、全部 t1 都是 NormalMap，按出现顺序成对交换
        if (len(t0) == len(t1)
                and all("diffuse" in x[2].lower() for x in t0)
                and all("normal" in x[2].lower() for x in t1)):
            pairs = list(zip(t0, t1))
        elif _is_legacy_slots(_slot_lines(ini, section)):
            pairs = [(t0[0], t1[0])]
        else:
            continue
        for a, b in pairs:
            idx_a, res_a = a[0], a[2]
            idx_b, res_b = b[0], b[2]
            ma = _PS_T_RE.match(ini.lines[idx_a])
            mb = _PS_T_RE.match(ini.lines[idx_b])
            if not ma or not mb:
                continue
            ini.lines[idx_a] = ini.lines[idx_a][:ma.start(5)] + res_b + ini.lines[idx_a][ma.end(5):]
            ini.lines[idx_b] = ini.lines[idx_b][:mb.start(5)] + res_a + ini.lines[idx_b][mb.end(5):]
        # 若 section 内没有 ORFix run 行则补上（插在 section 最后一个非空行之后）
        body = "\n".join(ini.lines[section.header_index + 1:min(section.end_index, len(ini.lines))])
        if not _ORFIX_RUN_RE.search(body):
            pos = min(section.end_index, len(ini.lines))
            while pos > section.header_index + 1 and not ini.lines[pos - 1].strip():
                pos -= 1
            ini.lines.insert(pos, f"{t0[0][3]}{ORFIX_RUN_LINE}")
        changed = True
    if changed:
        ini.save()
    return changed


# ---------------------------------------------------------------------------
# 3. 路径混用
# ---------------------------------------------------------------------------
def _check_path_issues(mod_root: Path, active_inis: List[Path], actions: List[Action]) -> None:
    """检查 filename/include 值内混用 / 与 \\ 的情况（高置信度）。"""
    for ini_path in active_inis:
        ini = read_ini(ini_path)
        rel = rel_to(ini_path, mod_root)
        for idx, ln in enumerate(ini.lines):
            s = ln.strip()
            if not s or s.startswith(";") or s.startswith("#"):
                continue
            m = _PATH_KEY_RE.match(ln)
            if not m:
                continue
            value = _strip_inline_comment(m.group(4))[0].strip()
            if "/" in value and "\\" in value:
                actions.append(Action(
                    kind="inifix",
                    rule="PATH-FIX",
                    title="路径分隔符混用",
                    detail=f"{ini_path.name} 第 {idx + 1} 行 {m.group(2)}={value} 混用了 / 与 \\，统一为 /",
                    files=[rel],
                    severity="fix",
                ))


def _strip_inline_comment(value: str) -> Tuple[str, str]:
    """把 '值 ; 注释' 拆成 (值, 注释含分号)；路径里几乎不会出现分号。"""
    if ";" in value:
        v, c = value.split(";", 1)
        return v, ";" + c
    return value, ""


def _fix_path_mixing(ini, ini_path: Path, action: Action) -> bool:
    changed = False
    for idx, ln in enumerate(ini.lines):
        s = ln.strip()
        if not s or s.startswith(";") or s.startswith("#"):
            continue
        m = _PATH_KEY_RE.match(ln)
        if not m:
            continue
        val, comment = _strip_inline_comment(m.group(4))
        if "/" in val and "\\" in val:
            new_val = val.replace("\\", "/")
            ini.lines[idx] = ln[:m.start(4)] + new_val + comment
            changed = True
    if changed:
        ini.save()
    return changed


# ---------------------------------------------------------------------------
# 4. INI 清理/提示
# ---------------------------------------------------------------------------
def _check_ini_issues(mod_root: Path, active_inis: List[Path], actions: List[Action]) -> None:
    for ini_path in active_inis:
        rel = rel_to(ini_path, mod_root)
        try:
            ini = read_ini(ini_path)

            if not ini.text.strip():
                actions.append(Action(
                    kind="inifix", rule="INI-CLEAN", title="空 INI 文件",
                    detail=f"INI {ini_path.name} 是空文件，无法提供任何绑定，建议删除或从压缩包重新解压",
                    files=[rel], severity="warn",
                ))
                continue

            if not ini.sections or not any(sec.name for sec in ini.sections):
                actions.append(Action(
                    kind="inifix", rule="INI-CLEAN", title="无 section 的 INI",
                    detail=f"INI {ini_path.name} 没有有效的 [Section]，3DMigoto 不会加载任何内容",
                    files=[rel], severity="warn",
                ))
                continue

            # 重复 section 名称
            seen: Dict[str, int] = {}
            dup_names: List[str] = []
            for sec in ini.sections:
                if not sec.name:
                    continue
                low = sec.name.lower()
                seen[low] = seen.get(low, 0) + 1
                if seen[low] == 2 and sec.name not in dup_names:
                    dup_names.append(sec.name)
            if dup_names:
                actions.append(Action(
                    kind="inifix", rule="INI-CLEAN", title="重复 section",
                    detail=f"INI {ini_path.name} 中重复定义了 section：{', '.join(dup_names[:5])}；后定义的会覆盖前者，可能造成绑定错乱，请人工确认",
                    files=[rel], severity="warn",
                ))

            # 旧版 ShaderRegex / AGMG 覆盖
            low_text = ini.text
            if _OLD_SHADER_RE.search(low_text):
                actions.append(Action(
                    kind="inifix", rule="TEX-OLD", title="检测到旧版 ShaderRegex / AGMG 写法",
                    detail=f"INI {ini_path.name} 含 ShaderRegex/AGMG 旧着色器覆盖，可能与 7.2 全局 ORFix 冲突导致变绿/材质异常；建议删除对应旧 shader 覆盖或换用 7.2 版 mod",
                    files=[rel], severity="warn",
                ))
        except Exception as exc:
            actions.append(Action(
                kind="inifix", rule="INI-CLEAN", title="INI 解析错误",
                detail=f"INI {ini_path.name} 解析失败: {exc}", files=[rel], severity="warn",
            ))


def _disable_duplicate_ini(ini_path: Path, action: Action, mod_root: Path) -> None:
    """禁用重复的 INI 文件：改名为 DISABLED_ 前缀（可一键回滚/启用）。"""
    new_name = f"DISABLED_{ini_path.name}"
    new_path = ini_path.parent / new_name
    if new_path.exists():
        # 目标已存在：若内容一致直接删除重复件（已备份），否则跳过
        try:
            if _norm_text(read_text(new_path)) == _norm_text(read_text(ini_path)):
                ini_path.unlink()
                return
        except OSError:
            pass
        action.error = f"目标文件 {new_name} 已存在，跳过禁用"
        action.applied = False
        return
    ini_path.rename(new_path)


def _clean_ini(ini, ini_path: Path, action: Action) -> bool:
    """保留接口：目前所有 INI-CLEAN 均为提示项，不做破坏性自动清理。"""
    return False
