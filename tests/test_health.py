"""角色查重（一个角色一个 Mod）/ 删除 Mod / 生效检测 自测。

运行：
    & 'D:\GenshinPS\tools\venv\Scripts\python.exe' 'D:\GenshinPS\ModMaster\tests\test_health.py'
所有写入都在 work/test_health_* 临时目录，不影响真实 GIMI\\Mods 与真实日志。
"""
from __future__ import annotations

import shutil
import sys
import time
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modmaster import chars, config, effective, pipeline, scanner  # noqa: E402

_WORK_ROOT = config.WORK_DIR


def _make_env(name: str) -> Path:
    base = _WORK_ROOT / f"test_health_{name}_{int(time.time() * 1000) % 100000}"
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    config.MODS_DIR = base / "Mods"
    config.BACKUP_ROOT = base / "backups"
    config.REPORT_DIR = base / "reports"
    config.WORK_DIR = base / "work"
    config.ensure_dirs()
    return base


def _zip(path: Path, mod_name: str, ini_text: str, extra: dict | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{mod_name}/merged.ini", ini_text)
        for k, v in (extra or {}).items():
            z.writestr(f"{mod_name}/{k}", v)
    return path


def _log_ts(dt: datetime) -> str:
    return dt.strftime("%a %b %d %H:%M:%S %Y")


class TestDuplicateGuard(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("dup")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_duplicate_ask_skip_then_replace_delete_old(self):
        old = _zip(self.base / "NahidaOld.zip", "NahidaOld", "[TextureOverrideA]\nhash = aaaaaaaa\n")
        new = _zip(self.base / "NahidaNew.zip", "NahidaNew", "[TextureOverrideA]\nhash = bbbbbbbb\n")
        r1 = pipeline.import_source(old, do_repair=False)
        self.assertTrue(r1.ok, r1.message + str(r1.errors))
        self.assertTrue((config.MODS_DIR / "NahidaOld" / "merged.ini").exists())

        # 1) 默认查重：检测到同角色 → 需要用户选择，不安装、不改动
        r2 = pipeline.import_source(new, do_repair=False)
        self.assertFalse(r2.ok)
        self.assertTrue(r2.needs_duplicate)
        info = r2.duplicate_info
        self.assertEqual(info["new"][0]["name"], "NahidaNew")
        self.assertIn("纳西妲", info["new"][0]["char_label"])
        matched = {m["name"] for m in info["matches"]}
        self.assertIn("NahidaOld", matched)
        self.assertTrue(any("同角色" in x for m in info["matches"] for x in m["reasons"]))
        self.assertFalse((config.MODS_DIR / "NahidaNew").exists())
        self.assertTrue((config.MODS_DIR / "NahidaOld").exists())

        # 2) 暂不导入：不安装、保留旧 Mod
        r3 = pipeline.import_source(new, do_repair=False, duplicate="skip")
        self.assertFalse(r3.ok)
        self.assertIn("暂不导入", r3.message)
        self.assertFalse((config.MODS_DIR / "NahidaNew").exists())
        self.assertTrue((config.MODS_DIR / "NahidaOld").exists())

        # 3) 删除旧 Mod 并导入新的：新版就位、旧版移入 _backups 回收站
        r4 = pipeline.import_source(new, do_repair=False, duplicate="replace", delete_old=["NahidaOld"])
        self.assertTrue(r4.ok, r4.message + str(r4.errors))
        self.assertEqual(r4.mod_name, "NahidaNew")
        self.assertTrue((config.MODS_DIR / "NahidaNew" / "merged.ini").exists())
        self.assertFalse((config.MODS_DIR / "NahidaOld").exists())
        self.assertEqual(r4.deleted_old, ["NahidaOld"])
        trash = list((config.MODS_DIR / "_backups").glob("deleted_NahidaOld_*"))
        self.assertTrue(trash and (trash[0] / "merged.ini").exists(), "旧 Mod 应完整移入 _backups 回收站")
        # 查重结果不再有冲突
        dup = chars.scan_duplicates()
        self.assertEqual(dup["summary"]["conflict_groups"], 0, dup["groups"])

    def test_different_character_not_flagged(self):
        a = _zip(self.base / "NahidaA.zip", "NahidaA", "[TextureOverrideA]\nhash = aaaaaaaa\n")
        b = _zip(self.base / "FurinaB.zip", "FurinaB", "[TextureOverrideA]\nhash = cccccccc\n")
        self.assertTrue(pipeline.import_source(a, do_repair=False).ok)
        r = pipeline.import_source(b, do_repair=False)
        self.assertTrue(r.ok, r.message + str(r.errors))
        self.assertFalse(r.needs_duplicate)
        self.assertTrue((config.MODS_DIR / "FurinaB").exists())

    def test_same_name_replace_is_not_treated_as_duplicate(self):
        src = _zip(self.base / "NahidaOld.zip", "NahidaOld", "[TextureOverrideA]\nhash = aaaaaaaa\n")
        self.assertTrue(pipeline.import_source(src, do_repair=False).ok)
        r0 = pipeline.import_source(src, do_repair=False)
        self.assertTrue(r0.needs_conflict)
        r = pipeline.import_source(src, do_repair=False, conflict="replace")
        self.assertTrue(r.ok, r.message + str(r.errors))
        self.assertFalse(r.needs_duplicate)

    def test_multi_mod_zip_checks_all_new_mods(self):
        # 一个压缩包内含 2 个同角色 Mod：一起被拦下，不安装任何一个
        z = self.base / "Multi.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("NahidaNew1/merged.ini", "[TextureOverrideA]\nhash = aaaaaaaa\n")
            zf.writestr("NahidaNew2/merged.ini", "[TextureOverrideA]\nhash = bbbbbbbb\n")
        existing = _zip(self.base / "NahidaOld.zip", "NahidaOld", "[TextureOverrideA]\nhash = aaaaaaaa\n")
        self.assertTrue(pipeline.import_source(existing, do_repair=False).ok)
        r = pipeline.import_source(z, do_repair=False)
        self.assertTrue(r.needs_duplicate)
        self.assertFalse((config.MODS_DIR / "NahidaNew1").exists())
        self.assertFalse((config.MODS_DIR / "NahidaNew2").exists())
        self.assertTrue((config.MODS_DIR / "NahidaOld" / "merged.ini").exists())

    def test_duplicate_disable_old_keeps_files_and_can_switch_back(self):
        # 玩家选择「禁用旧 Mod，启用现在的 Mod」：不删任何文件，之后可在 ModMaster 里来回切换
        old = _zip(self.base / "NahidaOld.zip", "NahidaOld", "[TextureOverrideA]\nhash = aaaaaaaa\n")
        new = _zip(self.base / "NahidaNew.zip", "NahidaNew", "[TextureOverrideA]\nhash = bbbbbbbb\n")
        r1 = pipeline.import_source(old, do_repair=False)
        self.assertTrue(r1.ok, r1.message + str(r1.errors))

        r2 = pipeline.import_source(new, do_repair=False, duplicate="replace", disable_old=["NahidaOld"])
        self.assertTrue(r2.ok, r2.message + str(r2.errors))
        self.assertEqual(r2.mod_name, "NahidaNew")
        self.assertEqual(r2.disabled_old, ["NahidaOld"])
        self.assertEqual(r2.deleted_old, [])
        self.assertIn("已禁用旧 Mod", r2.message)
        # 旧 Mod 文件全部保留，只把活动 INI 改成 DISABLED_*
        self.assertTrue((config.MODS_DIR / "NahidaOld" / "DISABLED_merged.ini").exists())
        self.assertFalse((config.MODS_DIR / "NahidaOld" / "merged.ini").exists())
        self.assertFalse((config.MODS_DIR / "_backups").exists()
                         and list((config.MODS_DIR / "_backups").glob("deleted_NahidaOld_*")))
        self.assertTrue((config.MODS_DIR / "NahidaNew" / "merged.ini").exists())

        # 只剩新 Mod 启用 → 不再有同角色冲突
        dup = chars.scan_duplicates()
        self.assertEqual(dup["summary"]["conflict_groups"], 0, dup["groups"])
        en = {a["name"]: a["enabled"] for a in dup["assignments"]}
        self.assertTrue(en["NahidaNew"])
        self.assertFalse(en["NahidaOld"])

        # 玩家在列表里切回旧 Mod：启用旧 Mod、禁用新 Mod（依旧不删任何文件）
        from modmaster import importer
        self.assertTrue(importer.set_enabled(config.MODS_DIR / "NahidaOld", True)["ok"])
        self.assertTrue(importer.set_enabled(config.MODS_DIR / "NahidaNew", False)["ok"])
        self.assertTrue((config.MODS_DIR / "NahidaOld" / "merged.ini").exists())
        self.assertTrue((config.MODS_DIR / "NahidaNew" / "DISABLED_merged.ini").exists())
        dup2 = chars.scan_duplicates()
        self.assertEqual(dup2["summary"]["conflict_groups"], 0, dup2["groups"])
        en2 = {a["name"]: a["enabled"] for a in dup2["assignments"]}
        self.assertTrue(en2["NahidaOld"])
        self.assertFalse(en2["NahidaNew"])

    def test_duplicate_disable_old_with_delete_old_together(self):
        # 同一次选择里同时有删除与禁用：各按其结果处理，不重复操作
        a = _zip(self.base / "NahidaA.zip", "NahidaA", "[TextureOverrideA]\nhash = aaaaaaaa\n")
        b = _zip(self.base / "NahidaB.zip", "NahidaB", "[TextureOverrideA]\nhash = bbbbbbbb\n")
        c = _zip(self.base / "NahidaC.zip", "NahidaC", "[TextureOverrideA]\nhash = cccccccc\n")
        self.assertTrue(pipeline.import_source(a, do_repair=False).ok)
        self.assertTrue(pipeline.import_source(b, do_repair=False, duplicate="off").ok)
        r = pipeline.import_source(c, do_repair=False, duplicate="replace",
                                   delete_old=["NahidaA"], disable_old=["NahidaB"])
        self.assertTrue(r.ok, r.message + str(r.errors))
        self.assertEqual(r.deleted_old, ["NahidaA"])
        self.assertEqual(r.disabled_old, ["NahidaB"])
        self.assertFalse((config.MODS_DIR / "NahidaA").exists())
        self.assertTrue((config.MODS_DIR / "NahidaB" / "DISABLED_merged.ini").exists())
        self.assertTrue((config.MODS_DIR / "NahidaC" / "merged.ini").exists())


class TestDisableMod(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("disable")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def _make_mod(self, name: str) -> Path:
        p = config.MODS_DIR / name
        p.mkdir(parents=True)
        (p / "merged.ini").write_text("[TextureOverrideA]\nhash = aaaaaaaa\n", encoding="utf-8")
        return p

    def test_disable_keeps_files_and_is_idempotent(self):
        self._make_mod("KleeMod")
        r = pipeline.disable_mod("KleeMod")
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["changed"])
        self.assertIn("已禁用", r["message"])
        self.assertTrue((config.MODS_DIR / "KleeMod" / "DISABLED_merged.ini").exists())
        self.assertFalse((config.MODS_DIR / "KleeMod" / "merged.ini").exists())
        # 再禁用一次：幂等，不报错、不再改文件
        r2 = pipeline.disable_mod("KleeMod")
        self.assertTrue(r2["ok"], r2)
        self.assertFalse(r2["changed"])
        self.assertIn("已是禁用状态", r2["message"])
        # 启用回来（切回）→ 原 INI 恢复，文件始终都在
        from modmaster import importer
        self.assertTrue(importer.set_enabled(config.MODS_DIR / "KleeMod", True)["ok"])
        self.assertTrue((config.MODS_DIR / "KleeMod" / "merged.ini").exists())

    def test_disable_mod_safety_refusals(self):
        self._make_mod("KleeMod")
        outside = self.base / "OutsideMod"
        outside.mkdir()
        (outside / "merged.ini").write_text("[TextureOverrideA]\nhash = aaaaaaaa\n", encoding="utf-8")
        for target in ("NoSuchMod", str(outside), str(config.MODS_DIR), str(config.MODS_DIR / "_backups"), ""):
            r = pipeline.disable_mod(target)
            self.assertFalse(r["ok"], f"不应允许禁用：{target!r}")
        self.assertTrue(outside.exists(), "Mods 之外的目录绝不能被动")
        self.assertTrue((config.MODS_DIR / "KleeMod" / "merged.ini").exists(), "拒绝时应不改动原 Mod")


class TestDeleteMod(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("del")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def _make_mod(self, name: str) -> Path:
        p = config.MODS_DIR / name
        p.mkdir(parents=True)
        (p / "merged.ini").write_text("[TextureOverrideA]\nhash = aaaaaaaa\n", encoding="utf-8")
        return p

    def test_delete_mod_moves_to_trash(self):
        self._make_mod("KleeMod")
        r = pipeline.delete_mod("KleeMod")
        self.assertTrue(r["ok"], r)
        self.assertFalse((config.MODS_DIR / "KleeMod").exists())
        moved = Path(r["moved_to"])
        self.assertTrue(moved.is_dir() and (moved / "merged.ini").exists())
        self.assertEqual(moved.parent, config.MODS_DIR / "_backups")
        self.assertTrue(moved.name.startswith("deleted_KleeMod_"))
        # 已不在 Mod 列表里
        self.assertNotIn("KleeMod", [p.name for p in scanner.list_mod_dirs()])

    def test_delete_mod_safety_refusals(self):
        self._make_mod("KleeMod")
        outside = self.base / "OutsideMod"
        outside.mkdir()
        (outside / "merged.ini").write_text("[TextureOverrideA]\nhash = aaaaaaaa\n", encoding="utf-8")
        for target in ("NoSuchMod", str(outside), str(config.MODS_DIR), str(config.MODS_DIR / "_backups"), ""):
            r = pipeline.delete_mod(target)
            self.assertFalse(r["ok"], f"不应允许删除：{target!r}")
        self.assertTrue(outside.exists(), "Mods 之外的目录绝不能被动")
        self.assertTrue((config.MODS_DIR / "KleeMod").exists())


class TestEffectiveCheck(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("eff")
        self.log = self.base / "d3d11_log.txt"

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def _make_mod(self, name: str, active: bool = True) -> Path:
        p = config.MODS_DIR / name
        p.mkdir(parents=True)
        ini = "merged.ini" if active else "DISABLED_merged.ini"
        (p / ini).write_text("[TextureOverrideA]\nhash = aaaaaaaa\n", encoding="utf-8")
        return p

    def test_effective_states_from_log(self):
        self._make_mod("EffMod")
        self._make_mod("NotLoadedMod")
        self._make_mod("OffMod", active=False)
        self._make_mod("赛诺")
        start = datetime.now() + timedelta(seconds=120)
        eff_ini = config.MODS_DIR / "EffMod" / "merged.ini"
        lines = [
            f"D3D11 DLL starting init - v 1.3.16 - {_log_ts(start)}",
            f'Processing "{eff_ini}"',
            r"[Resource\Mods\??\merged.ini\Texture\diffuse] created",
        ]
        self.log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        res = effective.check_effective(config.MODS_DIR, self.log)
        self.assertTrue(res["log_ok"])
        by = {m["name"]: m for m in res["mods"]}
        self.assertEqual(by["EffMod"]["status"], "effective")
        self.assertFalse(by["EffMod"]["stale"])
        self.assertEqual(by["NotLoadedMod"]["status"], "not_loaded")
        self.assertEqual(by["OffMod"]["status"], "inactive")
        self.assertEqual(by["赛诺"]["status"], "effective")
        self.assertIn("命名空间", " ".join(by["赛诺"]["reasons"]))
        self.assertEqual(res["summary"]["effective"], 2)
        self.assertEqual(res["summary"]["not_loaded"], 1)
        self.assertEqual(res["summary"]["enabled"], 3)
        self.assertFalse(res["summary"]["all_ok"])
        self.assertIn("NotLoadedMod", res["summary"]["problems"])

    def test_stale_after_ini_changed_and_missing_log(self):
        self._make_mod("StaleMod")
        old_start = datetime(2020, 1, 6, 10, 0, 0)  # 周一
        stale_ini = config.MODS_DIR / "StaleMod" / "merged.ini"
        self.log.write_text(
            f"D3D11 DLL starting init - v 1.3.16 - {_log_ts(old_start)}\n"
            f'Processing "{stale_ini}"' + "\n",
            encoding="utf-8",
        )
        res = effective.check_effective(config.MODS_DIR, self.log)
        by = {m["name"]: m for m in res["mods"]}
        self.assertEqual(by["StaleMod"]["status"], "effective")
        self.assertTrue(by["StaleMod"]["stale"])
        self.assertIn("重启游戏", " ".join(by["StaleMod"]["reasons"]))

        # 没被加载 + 启动后改过 → stale（刚修/刚导入，需重启验证）
        self._make_mod("FreshMod")
        res2 = effective.check_effective(config.MODS_DIR, self.log)
        by2 = {m["name"]: m for m in res2["mods"]}
        self.assertEqual(by2["FreshMod"]["status"], "stale")

        # 没有日志文件 → no_log
        res3 = effective.check_effective(config.MODS_DIR, self.base / "nope.txt")
        self.assertFalse(res3["log_ok"])
        self.assertTrue(all(m["status"] == "no_log" for m in res3["mods"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
