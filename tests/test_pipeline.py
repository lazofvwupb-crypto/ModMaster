"""pipeline 端到端自测：备份/回滚、导入(含冲突)、修复(真实模块可用时)、报告与回滚。

运行：
    & 'D:\GenshinPS\tools\venv\Scripts\python.exe' 'D:\GenshinPS\ModMaster\tests\test_pipeline.py'
所有写入都发生在 work/test_pipe_* 临时目录，不会触碰真实 GIMI\\Mods 或真实样本。
"""
from __future__ import annotations

import json
import shutil
import sys
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modmaster import config, fsutil, pipeline, scanner  # noqa: E402

INBOX = Path(r"D:\GenshinPS\mods-inbox")
ALL_MODULES = ["inifixes", "structure", "hashfix", "orfix_bridge"]
_WORK_ROOT = config.WORK_DIR  # 固定根：_make_env 会改写 config.WORK_DIR，不能让它自我嵌套


def _modules_ready() -> list[str]:
    return [m for m in ALL_MODULES if (ROOT / "modmaster" / f"{m}.py").exists()]


def _make_env(name: str) -> Path:
    base = _WORK_ROOT / f"test_pipe_{name}_{int(time.time() * 1000) % 100000}"
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    config.MODS_DIR = base / "Mods"
    config.BACKUP_ROOT = base / "backups"
    config.REPORT_DIR = base / "reports"
    config.WORK_DIR = base / "work"
    config.ensure_dirs()
    return base


OLD_CYNO_INI = """; 合成样本：4.7 时代旧哈希（Cyno）
[TextureOverrideCynoBody]
hash = fc54f147
vb1 = ResourceCynoBodyBlend
ps-t0 = ResourceCynoBodyDiffuse
ps-t1 = ResourceCynoBodyNormalMap
ps-t2 = ResourceCynoBodyLightMap
run = CommandList\\global\\ORFix\\ORFix
draw = 26779,0

[TextureOverrideCynoBlend]
hash = 75c82a0b
vb1 = ResourceCynoBlend
handling = skip
draw = 29226,0

[TextureOverrideCynoPosition]
hash = 4cc92f60
vb0 = ResourceCynoPosition

[TextureOverrideCynoVLR]
hash = 2e1e0f2a
override_vertex_count = 29226
override_byte_stride = 40

[ResourceCynoPosition]
type = Buffer
stride = 40
filename = CynoPosition.buf

[ResourceCynoBlend]
type = Buffer
stride = 32
filename = CynoBlend.buf

[ResourceCynoBodyDiffuse]
filename = CynoBodyDiffuse.dds

[ResourceCynoBodyNormalMap]
filename = CynoBodyNormalMap.dds

[ResourceCynoBodyLightMap]
filename = CynoBodyLightMap.dds
"""


class TestPipelineCore(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("core")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    # ---- 备份 / 回滚 ----
    def test_rollback_restores_changed_and_removes_created(self):
        mod = config.MODS_DIR / "BackMe"
        mod.mkdir(parents=True)
        ini = mod / "merged.ini"
        orig = "[TextureOverrideX]\nhash = 11111111\n"
        ini.write_text(orig, encoding="utf-8")
        (mod / "keep.dds").write_bytes(b"keep")
        # 模拟一次修复：备份 merged.ini，改写它，新建 created.txt，写 manifest
        bdir = config.BACKUP_ROOT / "BackMe_1"
        fsutil.backup_files(mod, bdir, ["merged.ini"])
        raw = {"created_files": ["created.txt"], "changed_files": ["merged.ini"],
               "applied": [{"rule": "HASH-72", "title": "t", "detail": "d", "files": ["merged.ini"], "applied": True}],
               "warnings": [], "errors": [], "backup_dir": str(bdir)}
        mod.name  # noqa
        pipeline._write_manifest(bdir, "repair", mod, "BackMe", raw)
        ini.write_text("[TextureOverrideX]\nhash = 22222222\n", encoding="utf-8")
        (mod / "created.txt").write_text("new", encoding="utf-8")
        # 回滚
        res = pipeline.rollback_mod(mod)
        self.assertTrue(res["ok"], res)
        self.assertEqual(ini.read_text(encoding="utf-8"), orig)
        self.assertFalse((mod / "created.txt").exists())
        self.assertTrue((mod / "keep.dds").exists())
        self.assertEqual(res["restored"], ["merged.ini"])
        self.assertEqual(res["removed"], ["created.txt"])
        # 已回滚的备份不再被 latest_backup_for 命中
        self.assertIsNone(pipeline.latest_backup_for(mod))
        res2 = pipeline.rollback_mod(mod)
        self.assertFalse(res2["ok"])

    # ---- 导入：zip + 冲突三策略（不做修复，测试导入核心）----
    def _make_zip(self, zip_path: Path) -> Path:
        with zipfile.ZipFile(zip_path, "w") as z:
            z.writestr("TestMod/merged.ini", "[TextureOverrideA]\nhash = 11111111\n")
            z.writestr("TestMod/a.dds", b"DDS " + b"\0" * 124)
        return zip_path

    def test_import_zip_conflict_ask_replace_rename_skip(self):
        src = self._make_zip(self.base / "TestMod.zip")
        # 1) 首次导入（无冲突）
        r1 = pipeline.import_source(src, conflict="ask", do_repair=False)
        self.assertTrue(r1.ok, r1.message + str(r1.errors))
        self.assertEqual(r1.mod_name, "TestMod")
        installed = config.MODS_DIR / "TestMod"
        self.assertTrue((installed / "merged.ini").exists())
        self.assertTrue(r1.report_md and Path(r1.report_md).exists())
        # 2) 再次导入 ask → 需要冲突选择，且未改动
        r2 = pipeline.import_source(src, conflict="ask", do_repair=False)
        self.assertFalse(r2.ok)
        self.assertTrue(r2.needs_conflict)
        self.assertTrue(r2.conflict_paths)
        # 3) 跳过 → 不动
        r3 = pipeline.import_source(src, conflict="skip", do_repair=False)
        self.assertFalse(r3.ok)
        self.assertFalse((installed / "merged.ini").read_text(encoding="utf-8") != "[TextureOverrideA]\nhash = 11111111\n")
        # 4) 保留两个 → 自动改名
        r4 = pipeline.import_source(src, conflict="rename", do_repair=False, duplicate="off")
        self.assertTrue(r4.ok, r4.message + str(r4.errors))
        self.assertNotEqual(r4.mod_name, "TestMod")
        self.assertTrue((config.MODS_DIR / r4.mod_name / "merged.ini").exists())
        # 5) 覆盖 → 旧版进 _backups
        inst_text = (installed / "merged.ini").read_text(encoding="utf-8")
        r5 = pipeline.import_source(src, conflict="replace", do_repair=False, duplicate="off")
        self.assertTrue(r5.ok, r5.message + str(r5.errors))
        self.assertEqual((installed / "merged.ini").read_text(encoding="utf-8"), inst_text)
        backups_dir = config.MODS_DIR / "_backups"
        self.assertTrue(backups_dir.exists() and any(backups_dir.iterdir()), "旧版未移入 _backups")

    # ---- 导入：文件夹源（不触碰源目录）----
    def test_import_folder_source(self):
        src = self.base / "SomeFolder" / "FolderMod"
        src.mkdir(parents=True)
        (src / "mod.ini").write_text("[TextureOverrideA]\nhash = 11111111\n", encoding="utf-8")
        (src / "x.dds").write_bytes(b"DDS")
        r = pipeline.import_source(src, conflict="ask", do_repair=False)
        self.assertTrue(r.ok, r.message + str(r.errors))
        self.assertTrue((config.MODS_DIR / "FolderMod" / "mod.ini").exists())
        # 源目录保持不变（复制到 work 处理）
        self.assertEqual((src / "mod.ini").read_text(encoding="utf-8"), "[TextureOverrideA]\nhash = 11111111\n")

    # ---- 导入回滚：0 修复导入也能撤销（移入 _backups 不删除）；覆盖导入回滚恢复旧版本 ----
    def test_import_rollback_undo_and_replace_restores_old(self):
        src = self._make_zip(self.base / "TestMod.zip")
        r1 = pipeline.import_source(src, conflict="ask", do_repair=False)
        self.assertTrue(r1.ok, r1.message + str(r1.errors))
        self.assertTrue(r1.backup_dir and Path(r1.backup_dir).exists(), "导入应写回滚清单，即使 0 修复")
        installed = config.MODS_DIR / "TestMod"
        rb = pipeline.rollback_mod(installed)
        self.assertTrue(rb["ok"], rb)
        self.assertEqual(rb.get("kind"), "import")
        self.assertFalse(installed.exists(), "撤销导入后 Mod 应移入 _backups")
        moved = list((config.MODS_DIR / "_backups").glob("removed_TestMod_*"))
        self.assertTrue(moved and (moved[0] / "merged.ini").exists(), "Mod 文件应保留在 _backups，不删除")
        self.assertFalse(pipeline.rollback_mod(installed)["ok"], "已撤销的导入不应再次回滚")

        def make(name: str, text: str) -> Path:
            p = self.base / name
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("KeepMe/merged.ini", text)
            return p

        r2 = pipeline.import_source(make("Old.zip", "[TextureOverrideA]\nhash = aaaaaaaa\n"), conflict="replace", do_repair=False)
        self.assertTrue(r2.ok, r2.message + str(r2.errors))
        r3 = pipeline.import_source(make("New.zip", "[TextureOverrideA]\nhash = bbbbbbbb\n"), conflict="replace", do_repair=False)
        self.assertTrue(r3.ok, r3.message + str(r3.errors))
        self.assertIn("bbbbbbbb", (config.MODS_DIR / "KeepMe" / "merged.ini").read_text(encoding="utf-8"))
        rb2 = pipeline.rollback_mod(config.MODS_DIR / "KeepMe")
        self.assertTrue(rb2["ok"], rb2)
        self.assertIn("aaaaaaaa", (config.MODS_DIR / "KeepMe" / "merged.ini").read_text(encoding="utf-8"),
                      "回滚覆盖导入应恢复旧版本")

    def test_import_invalid_source(self):
        r = pipeline.import_source(self.base / "nope.zip", conflict="ask", do_repair=False)
        self.assertFalse(r.ok)
        self.assertTrue(r.errors)
        r2 = pipeline.import_source(self.base / "empty.zip", conflict="ask", do_repair=False) if False else None
        # 空 zip
        z = self.base / "empty.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("readme.txt", "no mod here")
        r3 = pipeline.import_source(z, conflict="ask", do_repair=False)
        self.assertFalse(r3.ok)
        self.assertTrue(r3.errors)

    def test_list_mods(self):
        mod = config.MODS_DIR / "Listed"
        mod.mkdir(parents=True)
        (mod / "merged.ini").write_text("[TextureOverrideA]\nhash = 11111111\n", encoding="utf-8")
        mods = pipeline.list_mods()
        names = [m["name"] for m in mods]
        self.assertIn("Listed", names)
        m = next(x for x in mods if x["name"] == "Listed")
        self.assertIn("stats", m)
        self.assertTrue(m["enabled"])


@unittest.skipUnless(all(m in _modules_ready() for m in ALL_MODULES), f"修复模块尚未全部就绪：{_modules_ready()}")
class TestPipelineRepair(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("repair")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def _mod_old_cyno(self) -> Path:
        mod = config.MODS_DIR / "OldCyno"
        mod.mkdir(parents=True)
        (mod / "merged.ini").write_text(OLD_CYNO_INI, encoding="utf-8")
        (mod / "CynoPosition.buf").write_bytes(b"\0" * (29226 * 40))
        (mod / "CynoBlend.buf").write_bytes(b"\0" * (29226 * 32))
        for n in ("CynoBodyDiffuse.dds", "CynoBodyNormalMap.dds", "CynoBodyLightMap.dds"):
            (mod / n).write_bytes(b"DDS " + b"\0" * 124)
        return mod

    def test_old_hash_mod_repair_report_rollback(self):
        mod = self._mod_old_cyno()
        orig = (mod / "merged.ini").read_text(encoding="utf-8")
        raw = pipeline.repair_mod(mod)
        self.assertTrue(raw.get("ok"), raw.get("errors"))
        self.assertTrue(raw.get("report_md") and Path(raw["report_md"]).exists())
        self.assertTrue(raw.get("report_json") and Path(raw["report_json"]).exists())
        applied = raw.get("applied", [])
        self.assertTrue(applied, f"没有应用任何修复：{raw.get('actions')}")
        rules = " ".join(a.get("rule", "") for a in applied)
        self.assertIn("HASH", rules, f"旧哈希未被修复：{rules}")
        new_text = (mod / "merged.ini").read_text(encoding="utf-8")
        self.assertNotIn("fc54f147", new_text, "旧 draw 哈希仍然存在")
        self.assertIn("75b1de60", new_text, "新 draw 哈希未写入")
        md = Path(raw["report_md"]).read_text(encoding="utf-8")
        self.assertIn("OldCyno", md)
        # 回滚
        res = pipeline.rollback_mod(mod)
        self.assertTrue(res["ok"], res)
        self.assertEqual((mod / "merged.ini").read_text(encoding="utf-8"), orig)

    def test_real_sample_keqing_zip_import_repair_rollback(self):
        src = INBOX / "keqing_radiant_melody.zip"
        if not src.exists():
            self.skipTest("样本 zip 不存在")
        r = pipeline.import_source(src, conflict="ask", do_repair=True)
        self.assertTrue(r.ok, r.message + str(r.errors))
        installed = Path(r.mod_dir)
        self.assertTrue(installed.exists())
        ini = installed / "KeqingRadiantMelody.ini"
        self.assertTrue(ini.exists())
        text = ini.read_text(encoding="utf-8")
        # 7.2 新哈希保持不变
        for h in ("3aaf3e94", "0bf8e621", "723848fe", "ccc33b79", "cbf1894b"):
            self.assertIn(h, text, f"7.2 哈希 {h} 被破坏")
        # 结构模块应补 VLR 的 override_vertex_count/stride
        self.assertIn("override_vertex_count", text, "VLR override_vertex_count 未补全")
        self.assertIn("29226", text, "VLR 顶点数不正确")
        self.assertTrue(r.backup_dir and Path(r.backup_dir).exists())
        # 回滚导入：撤销导入（Mod 移入 _backups，不删除文件；若覆盖过旧版本会恢复）
        rb = pipeline.rollback_mod(installed)
        self.assertTrue(rb["ok"], rb)
        self.assertFalse(installed.exists(), "撤销导入后 Mod 应移入 _backups")

    def test_repair_all_and_scan_mods(self):
        m1 = self._mod_old_cyno()
        m2 = config.MODS_DIR / "Healthy"
        m2.mkdir(parents=True)
        # 用 ORFix 修复后的 Cyno INI 作为“健康”样本的近似：仅含新哈希与完整 VLR/材质绑定、存在所有资源
        (m2 / "merged.ini").write_text(OLD_CYNO_INI.replace("fc54f147", "75b1de60").replace("4cc92f60", "226f076e"), encoding="utf-8")
        (m2 / "CynoPosition.buf").write_bytes(b"\0" * (29226 * 40))
        (m2 / "CynoBlend.buf").write_bytes(b"\0" * (29226 * 32))
        for n in ("CynoBodyDiffuse.dds", "CynoBodyNormalMap.dds", "CynoBodyLightMap.dds"):
            (m2 / n).write_bytes(b"DDS " + b"\0" * 124)
        scan = pipeline.scan_mods()
        self.assertIn("OldCyno", scan)
        self.assertTrue(any(a.get("severity") == "fix" for a in scan["OldCyno"]), scan["OldCyno"])
        results = pipeline.repair_all()
        names = [r["mod_name"] for r in results]
        self.assertIn("OldCyno", names)
        old_raw = next(r for r in results if r["mod_name"] == "OldCyno")
        self.assertTrue(old_raw["applied"])
        # 二次扫描：OldCyno 不应再报哈希问题
        scan2 = pipeline.scan_mods()
        self.assertFalse([a for a in scan2["OldCyno"] if "HASH" in a.get("rule", "") and a.get("severity") == "fix"],
                         scan2["OldCyno"])


@unittest.skipUnless(set(_modules_ready()) >= {"inifixes", "hashfix"}, f"模块未就绪：{_modules_ready()}")
class TestPipelineMultiIni(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("multi")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_duplicate_active_ini_conflict(self):
        mod = config.MODS_DIR / "MultiIni"
        mod.mkdir(parents=True)
        body = "[TextureOverrideCynoBody]\nhash = 75b1de60\nvb1 = ResourceCynoBlend\n"
        (mod / "A.ini").write_text(body, encoding="utf-8")
        (mod / "B.ini").write_text(body, encoding="utf-8")
        raw = pipeline.repair_mod(mod)
        self.assertTrue(raw.get("ok"), raw.get("errors"))
        active = scanner.iter_active_inis(mod)
        self.assertEqual(len(active), 1, f"活动 INI 应只剩 1 个：{[p.name for p in active]}")
        self.assertTrue(any("INIFIX" in a.get("rule", "") or "INI" in a.get("rule", "") for a in raw["applied"]),
                        raw.get("applied"))
        res = pipeline.rollback_mod(mod)
        self.assertTrue(res["ok"])
        self.assertEqual(len(scanner.iter_active_inis(mod)), 2)


class TestWriteReportNaming(unittest.TestCase):
    """报告命名回归：mod 名里带点（如 'Xianyun ChenyuVale v1.2'）不能让报告名塌名/死循环。

    旧实现用 ``base.with_suffix(".md")``：名字里的 ".2_<ts>" 会被当成后缀整段替换，
    报告名塌成 "... v1.md"；一旦该文件已存在，while 条件恒为真 → 一键修复 CPU 打满卡死。
    """

    def setUp(self):
        self.base = _make_env("reportname")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def _raw(self) -> dict:
        return {"mod_root": str(config.MODS_DIR / "My Char v1.2"), "applied": [], "actions": [],
                "errors": [], "warnings": []}

    def test_dotted_name_does_not_collide_with_truncated_name(self):
        # 预置旧实现会产生的「塌名」文件：若仍用 with_suffix，新报告会撞上它
        stale = config.REPORT_DIR / "修复_My Char v1.md"
        stale.write_text("stale", encoding="utf-8")
        md, js = pipeline.write_report("修复", "My Char v1.2", self._raw())
        md_p, js_p = Path(md), Path(js)
        self.assertTrue(md_p.exists())
        self.assertTrue(js_p.exists())
        self.assertNotEqual(md_p.name, stale.name)          # 没有塌名
        self.assertIn("v1.2_", md_p.name)                    # 版本号与时间戳都还在
        self.assertIn("v1.2_", js_p.name)
        self.assertEqual(stale.read_text(encoding="utf-8"), "stale")   # 旧文件没被覆盖

    def test_repeated_writes_get_unique_names(self):
        first, _ = pipeline.write_report("修复", "My Char v1.2", self._raw())
        second, _ = pipeline.write_report("修复", "My Char v1.2", self._raw())
        self.assertNotEqual(first, second)
        self.assertTrue(Path(first).exists() and Path(second).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
