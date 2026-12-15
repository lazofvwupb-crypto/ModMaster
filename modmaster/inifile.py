"""INI（3DMigoto 风格）轻量解析与编辑工具。

3DMigoto 的 ini 是“逐行 + [Section]”的文本，不是标准 configparser（存在重复 key、
大小写不敏感、中文/反斜杠转义等），所以这里用保留原始行的方式处理。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .fsutil import decode_text, read_text, write_text

SECTION_RE = re.compile(r"^\s*\[([^\]]+?)\]\s*$")
KEYVAL_RE = re.compile(r"^(\s*)([A-Za-z_][\w\-\.]*)(\s*=\s*)(.*)$")


@dataclass
class IniSection:
    name: str
    header_index: int          # 在 lines 中的下标
    end_index: int             # 不含（下一个 section header 或文件尾）
    lines: list[str] = field(default_factory=list)  # 属于该 section 的全部原始行（含 header）

    def body(self) -> list[str]:
        return self.lines[1:]


@dataclass
class IniFile:
    path: Path
    text: str
    encoding: str
    lines: list[str]
    sections: list[IniSection]

    def section(self, name: str) -> IniSection | None:
        low = name.lower()
        for s in self.sections:
            if s.name.lower() == low:
                return s
        return None

    def to_text(self) -> str:
        return "\n".join(self.lines) if self.lines else ""

    def save(self) -> None:
        # 尽量保留原文件的换行风格与结尾换行
        eol = "\r\n" if "\r\n" in self.text else "\n"
        text = eol.join(self.lines)
        if self.lines and self.text.endswith(("\n", "\r")):
            text += eol
        write_text(self.path, text, self.encoding)


def split_lines(text: str) -> list[str]:
    """按 \n 切行并去掉行尾 \r；保留空行。最后一行若以换行结尾不会产生多余空串。"""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [ln[:-1] if ln.endswith("\r") else ln for ln in lines]


def join_lines(lines: list[str], eol: str = "\r\n", trailing_newline: bool = True) -> str:
    out = eol.join(lines)
    if trailing_newline:
        out += eol
    return out


def parse_sections(lines: list[str]) -> list[IniSection]:
    """把行列表解析为 section 列表；section 之前的行归入一个名为 '' 的隐式 section。"""
    sections: list[IniSection] = []
    cur_name = ""
    cur_start = 0
    for i, ln in enumerate(lines):
        m = SECTION_RE.match(ln)
        if m:
            if i > cur_start or cur_name:
                sections.append(IniSection(cur_name, cur_start, i, lines[cur_start:i]))
            cur_name = m.group(1).strip()
            cur_start = i
    if cur_start < len(lines):
        sections.append(IniSection(cur_name, cur_start, len(lines), lines[cur_start:]))
    return sections


def read_ini(path: Path | str) -> IniFile:
    p = Path(path)
    raw = p.read_bytes()
    text, enc = decode_text(raw)
    compact = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = split_lines(compact)
    return IniFile(path=p, text=text, encoding=enc, lines=lines, sections=parse_sections(lines))


def get_kv(line: str) -> tuple[str, str] | None:
    """解析 'key = value' 行，返回 (key, value)（均去首尾空白）。"""
    m = KEYVAL_RE.match(line)
    if not m:
        return None
    return m.group(2), m.group(4).strip()


def is_comment(line: str) -> bool:
    s = line.strip()
    return s.startswith(";") or s.startswith("#")


def is_disabled_name(name: str) -> bool:
    """文件名是否被 3DMigoto 视为禁用（DISABLED 前缀或常见备份后缀）。"""
    low = name.lower()
    if low.startswith("disabled"):
        return True
    if low.endswith((".bak", ".disabled", ".orig", ".old", ".backup")):
        return True
    if ".disabled." in low or "_backup" in low or low.startswith("backup"):
        return True
    return False


def is_ini_path(path: Path) -> bool:
    return path.suffix.lower() == ".ini"
