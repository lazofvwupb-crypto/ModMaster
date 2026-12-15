"""多版本包（一个文件夹多个版本）导入合并 / 切换版本 自测。

运行：
    & 'D:\\GenshinPS\\tools\\venv\\Scripts\\python.exe' 'D:\\GenshinPS\\ModMaster\\tests\\test_variants.py'
所有写入都在 work/test_variants_* 临时目录，不影响真实 GIMI\\Mods。
"""
from __future__ import annotations

import shutil
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modmaster import chars, config, pipeline  # noqa: E402

_WORK_ROOT = config.WORK_DIR

_VARIANT_INI = (
    "[TextureOverrideTartaglia]\n"
    "hash = 531d9358\n"
    "run = CommandListTartaglia\n"
    "\n"
    "[CommandListTartaglia]\n"
    "ib = ResourceTartagliaIB\n"
    "ps-t0 = ResourceTartagliaDiffuse\n"
    "ps-t1 = ResourceTartagliaLightMap\n"
    "\n"
    "[TextureOverrideTartagliaPosition]\n"
    "hash = 186eac84\n"
)


def _make_env(name: str) -> Path:
    base = _WORK_ROOT / f"test_variants_{name}_{int(time.time() * 1000) % 100000}"
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    config.MODS_DIR = base / "Mods"
    config.BACKUP_ROOT = base / "backups"
    config.REPORT_DIR = base / "reports"
    config.WORK_DIR = base / "work"
    config.ensure_dirs()
    return base


def _mk_variant(parent: Path, dir_name: str) -> Path:
    """造一个变体目录：根级 merged.ini（活动）+ 一个嵌套子目录（子 INI 已禁用）。"""
    d = parent / dir_name
    (d / "1 - form").mkdir(parents=True, exist_ok=True)
    (d / "merged.ini").write_text(_VARIANT_INI, encoding="utf-8")
    (d / "1 - form" / "DISABLEDChilde.ini").write_text(
        "[TextureOverrideForm]\nhash = 531d9358\n", encoding="utf-8")
    return d


def _mk_variant_pack(parent: Path) -> Path:
    pack = parent / "ImmersiveTartaglia"
    pack.mkdir(parents=True, exist_ok=True)
    for lbl in ("v1", "v2", "v3", "v4 - manual"):
        _mk_variant(pack, f"ImmersiveTartaglia ({lbl})")
    return pack


class TestVariantParts(unittest.TestCase):
    def test_variant_parts(self):
        self.assertEqual(pipeline._variant_parts("ImmersiveTartaglia (v4 - manual)"),
                         ("ImmersiveTartaglia", "v4 - manual"))
        self.assertEqual(pipeline._variant_parts("Navia (o)"), ("Navia", "o"))
        self.assertEqual(pipeline._variant_parts("可莉"), ("可莉", ""))
        self.assertEqual(pipeline._variant_parts("新建文件夹 (8)"), ("新建文件夹", "8"))

    def test_choose_default_variant_prefers_manual(self):
        self.assertEqual(pipeline._choose_default_variant(["v1", "v2", "v3", "v4 - manual"]), "v4 - manual")
        self.assertEqual(pipeline._choose_default_variant(["v1", "v2", "v3"]), "v1")
        self.assertEqual(pipeline._choose_default_variant(["手动版", "自动版"]), "手动版")

    def test_group_plan_items_merges_variant_pack(self):
        base = _make_env("group")
        try:
            pack = _mk_variant_pack(base / "src")
            named = [(p, p.name) for p in sorted(pack.iterdir())]
            items = pipeline._group_plan_items(named)
            self.assertEqual(len(items), 1)
            it = items[0]
            self.assertEqual(it["kind"], "group")
            self.assertEqual(it["name"], "ImmersiveTartaglia")
            self.assertEqual([v["label"] for v in it["variants"]],
                             ["v1", "v2", "v3", "v4 - manual"])
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_unrelated_or_plain_names_stay_separate(self):
        items = pipeline._group_plan_items([
            (Path("C:/x/KleeMod"), "KleeMod"),
            (Path("C:/x/OtherMod"), "OtherMod"),
            (Path("C:/x/Furina (v1)"), "Furina (v1)"),
        ])
        self.assertEqual([(i["kind"], i["name"]) for i in items],
                         [("single", "KleeMod"), ("single", "OtherMod"), ("single", "Furina (v1)")])


class TestVariantImport(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("import")
        self.pack = _mk_variant_pack(self.base / "src")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_import_variant_pack_merges_into_one_folder(self):
        r = pipeline.import_source(self.pack, do_repair=False, duplicate="off")
        self.assertTrue(r.ok, r.message + str(r.errors))
        self.assertEqual(r.mod_name, "ImmersiveTartaglia")
        mod_dir = config.MODS_DIR / "ImmersiveTartaglia"
        self.assertTrue(mod_dir.is_dir())
        # 只装成一个文件夹：其下是 4 个版本子目录，各自带 merged.ini
        vs = pipeline.list_variants(mod_dir)
        self.assertEqual([v["name"] for v in vs], ["v1", "v2", "v3", "v4 - manual"])
        for v in vs:
            self.assertTrue((Path(v["path"]) / "merged.ini").exists()
                            or (Path(v["path"]) / "DISABLED_merged.ini").exists())
        # 只启用默认版本（优先 manual）；其余版本被禁用（根级 merged.ini → DISABLED_merged.ini）
        enabled = [v["name"] for v in vs if v["enabled"]]
        self.assertEqual(enabled, ["v4 - manual"])
        for lbl in ("v1", "v2", "v3"):
            self.assertTrue((mod_dir / lbl / "DISABLED_merged.ini").exists())
            self.assertFalse((mod_dir / lbl / "merged.ini").exists())
        # 嵌套子目录里的 DISABLEDChilde.ini 不动
        for lbl in ("v1", "v2", "v3", "v4 - manual"):
            self.assertTrue((mod_dir / lbl / "1 - form" / "DISABLEDChilde.ini").exists())
        self.assertIn("多版本包", r.message)
        self.assertIn("v4 - manual", r.message)
        self.assertEqual(r.installed, [str(mod_dir)])

    def test_switch_variant_enables_only_selected(self):
        r = pipeline.import_source(self.pack, do_repair=False, duplicate="off")
        self.assertTrue(r.ok, r.message + str(r.errors))
        mod_dir = config.MODS_DIR / "ImmersiveTartaglia"

        res = pipeline.switch_variant(mod_dir, "v2")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["active"], "v2")
        vs = {v["name"]: v for v in pipeline.list_variants(mod_dir)}
        self.assertEqual([n for n, v in vs.items() if v["enabled"]], ["v2"])
        self.assertFalse((mod_dir / "v4 - manual" / "merged.ini").exists())
        self.assertTrue((mod_dir / "v4 - manual" / "DISABLED_merged.ini").exists())
        self.assertTrue((mod_dir / "v2" / "merged.ini").exists())

        # 幂等：切到当前已启用的版本不报错、不重复改名
        res2 = pipeline.switch_variant(mod_dir, "v2")
        self.assertTrue(res2["ok"], res2)
        self.assertEqual(res2["changed"], [])
        vs = {v["name"]: v for v in pipeline.list_variants(mod_dir)}
        self.assertEqual([n for n, v in vs.items() if v["enabled"]], ["v2"])

        # 切回 v4 - manual
        res3 = pipeline.switch_variant(mod_dir, "v4 - manual")
        self.assertTrue(res3["ok"], res3)
        vs = {v["name"]: v for v in pipeline.list_variants(mod_dir)}
        self.assertEqual([n for n, v in vs.items() if v["enabled"]], ["v4 - manual"])

        # 不存在的版本
        res4 = pipeline.switch_variant(mod_dir, "v9")
        self.assertFalse(res4["ok"])

    def test_plain_mod_is_not_variant_pack(self):
        src = self.base / "PlainMod"
        src.mkdir(parents=True, exist_ok=True)
        (src / "merged.ini").write_text(_VARIANT_INI, encoding="utf-8")
        r = pipeline.import_source(src, do_repair=False, duplicate="off")
        self.assertTrue(r.ok, r.message + str(r.errors))
        self.assertEqual(pipeline.list_variants(config.MODS_DIR / "PlainMod"), [])
        res = pipeline.switch_variant(config.MODS_DIR / "PlainMod", "v1")
        self.assertFalse(res["ok"])
        self.assertIn("不是多版本包", res["message"])

    def test_variant_pack_duplicate_check_uses_base_name(self):
        # 先装一个普通版，再导多版本包 → 应触发同角色查重（以合并后的包名对比）
        old = self.base / "ImmersiveTartagliaOld"
        old.mkdir(parents=True, exist_ok=True)
        (old / "merged.ini").write_text(_VARIANT_INI, encoding="utf-8")
        r0 = pipeline.import_source(old, do_repair=False, duplicate="off")
        self.assertTrue(r0.ok, r0.message + str(r0.errors))
        # 包名与旧 Mod 名不同（ImmersiveTartaglia vs ImmersiveTartagliaOld）→ 同角色应拦住
        r = pipeline.import_source(self.pack, do_repair=False)
        self.assertFalse(r.ok)
        self.assertTrue(r.needs_duplicate, r.message)
        self.assertEqual(r.duplicate_info["new"][0]["name"], "ImmersiveTartaglia")
        self.assertIn("ImmersiveTartagliaOld", {m["name"] for m in r.duplicate_info["matches"]})
        self.assertFalse((config.MODS_DIR / "ImmersiveTartaglia").exists())
        # 允许安装（不删旧）：成功且仍只启用默认版本
        r2 = pipeline.import_source(self.pack, do_repair=False, duplicate="off")
        self.assertTrue(r2.ok, r2.message + str(r2.errors))
        dup = chars.scan_duplicates()
        self.assertGreaterEqual(dup["summary"]["conflict_groups"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
