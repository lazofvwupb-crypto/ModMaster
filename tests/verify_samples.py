"""真实样本端到端验证：把 mods-inbox 里的 zip 逐个导入临时 Mods（不碰真实 Mods），
走完整「解压→定位→修复→安装」，再二次扫描验证幂等，并回滚。

运行：
    & 'D:\GenshinPS\tools\venv\Scripts\python.exe' 'D:\GenshinPS\ModMaster\tests\verify_samples.py' [zip路径 ...]
"""
from __future__ import annotations

import shutil
import sys
import time
from collections import Counter
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modmaster import config, pipeline, scanner  # noqa: E402

INBOX = Path(r"D:\GenshinPS\mods-inbox")
DEFAULT_SAMPLES = [
    "keqing_radiant_melody.zip",
    "NahidaRedesign_v2_pale_2026-12-10.zip",
    "Ayaka_Snowflakes_Grace_2026-11-18.zip",
    "cyno_miju_720999.zip",
    "reference-raiden-mei-639123.zip",
]


def main() -> int:
    samples = sys.argv[1:] or [str(INBOX / n) for n in DEFAULT_SAMPLES if (INBOX / n).exists()]
    base = config.WORK_DIR / f"verify_{time.strftime('%H%M%S')}"
    base.mkdir(parents=True, exist_ok=True)
    config.MODS_DIR = base / "Mods"
    config.BACKUP_ROOT = base / "backups"
    config.REPORT_DIR = base / "reports"
    config.WORK_DIR = base / "work"
    config.ensure_dirs()
    print(f"临时环境：{base}\n")
    failed = 0
    for src in samples:
        src_p = Path(src)
        print("=" * 78)
        print(f"样本：{src_p.name}")
        t0 = time.time()
        r = pipeline.import_source(src_p, conflict="ask", do_repair=True)
        dt = time.time() - t0
        if not r.ok:
            failed += 1
            print(f"  ❌ 导入失败：{r.message} errors={r.errors[:3]}")
            continue
        applied = [a for a in r.actions if a.get("applied")]
        warns = [a for a in r.actions if a.get("severity") == "warn" and not a.get("applied")]
        cnt = Counter(a.get("rule", "?") for a in applied)
        print(f"  ✅ 安装到 {Path(r.mod_dir).name}  耗时 {dt:.1f}s")
        print(f"  自动修复 {len(applied)} 项：{dict(cnt)}")
        for a in applied:
            print(f"    ✔ [{a.get('rule')}] {a.get('title')} :: {str(a.get('detail', ''))[:110]}")
        if warns:
            print(f"  ⚠ 需注意 {len(warns)} 项：")
            for a in warns:
                print(f"    ! [{a.get('rule')}] {a.get('title')} :: {str(a.get('detail', ''))[:110]}")
        # 二次扫描（幂等）
        scan = pipeline.plan_mod(Path(r.mod_dir))
        fixes2 = [a for a in scan if a.get("severity") == "fix"]
        warns2 = [a for a in scan if a.get("severity") == "warn" and not a.get("applied")]
        c2 = Counter(a.get("rule", "?") for a in fixes2)
        print(f"  二次扫描：待修 {len(fixes2)} 项 {dict(c2)}；需注意 {len(warns2)} 项")
        for a in fixes2:
            print(f"    ↻ [{a.get('rule')}] {a.get('title')} :: {str(a.get('detail', ''))[:110]}")
        # 回滚验证
        rb = pipeline.rollback_mod(Path(r.mod_dir))
        print(f"  回滚：{rb.get('message')}")
        if not rb.get("ok"):
            print("  ❌ 回滚失败")
            failed += 1
    print("=" * 78)
    print("全部通过 ✅" if failed == 0 else f"存在 {failed} 个失败 ❌")
    print(f"（临时目录保留供检查：{base}）")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
