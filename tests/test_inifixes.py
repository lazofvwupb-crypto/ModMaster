"""inifixes.py 模块测试（对应新版规则：TEX-SLOT / INI-DUP / PATH-FIX / INI-CLEAN / TEX-OLD）"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modmaster import inifixes
from modmaster.fsutil import restore_backup, read_text

ORFIX = "run = CommandList\\global\\ORFix\\ORFix"


class InifixesTestBase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="mm_inifix_"))
        self.mod_root = self.temp_dir / "mod"
        self.mod_root.mkdir()
        self.backup_dir = self.temp_dir / "backup"
        self.backup_dir.mkdir()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def write(self, name: str, text: str) -> Path:
        p = self.mod_root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def plan(self):
        return inifixes.plan(self.mod_root)

    def apply(self):
        return inifixes.apply(self.mod_root, self.backup_dir)


CLEAN_MAIN = f"""[TextureOverrideTestPosition]
hash = 226f076e
run = CommandListTestPosition

[ResourceTestPosition]
type = Buffer
stride = 40
filename = ./TestPosition.buf

[CommandListTestPosition]
vb0 = ResourceTestPosition.0
ps-t0 = ResourceTestNormalMap.0
ps-t1 = ResourceTestDiffuse.0
ps-t2 = ResourceTestLightMap.0
{ORFIX}
"""


class TestTextureSlots(InifixesTestBase):
    def test_legacy_single_branch_fixed(self):
        self.write("old.ini", """[TextureOverrideOldPosition]
hash = 12345678
run = CommandListOldPosition

[ResourceOldPosition]
type = Buffer
stride = 40
filename = ./OldPosition.buf

[CommandListOldPosition]
; 旧版绑定：ps-t0=Diffuse, ps-t1=NormalMap
\tps-t0 = ResourceOldDiffuse.0 ; 漫反射
\tps-t1 = ResourceOldNormalMap.0 ; 法线
""")
        actions = self.plan()
        tex = [a for a in actions if a.rule == "TEX-SLOT"]
        self.assertEqual(len(tex), 1)
        self.assertEqual(tex[0].severity, "fix")
        self.assertIn("ps-t0=ResourceOldDiffuse.0", tex[0].detail)
        self.assertIn("旧版贴图槽位绑定", tex[0].title)

        applied = self.apply()
        self.assertTrue(any(a.rule == "TEX-SLOT" and a.applied for a in applied))

        text = read_text(self.mod_root / "old.ini")
        self.assertIn("ps-t0 = ResourceOldNormalMap.0 ; 漫反射", text)
        self.assertIn("ps-t1 = ResourceOldDiffuse.0 ; 法线", text)
        self.assertIn(ORFIX, text)
        # 备份存在且保留原始内容
        baks = list(self.backup_dir.rglob("old.ini"))
        self.assertEqual(len(baks), 1)
        self.assertIn("ps-t0 = ResourceOldDiffuse.0", read_text(baks[0]))

        # 幂等：再次 plan 不再有 TEX-SLOT fix
        self.assertEqual([a for a in self.plan() if a.rule == "TEX-SLOT"], [])

    def test_legacy_multi_branch_fixed(self):
        self.write("branch.ini", """[TextureOverrideOldPosition]
hash = 12345678
run = CommandListOldPosition

[CommandListOldPosition]
if $swapvar == 0
\tps-t0 = ResourceOldDiffuse.0
\tps-t1 = ResourceOldNormalMap.0
else if $swapvar == 1
\tps-t0 = ResourceOldDiffuse.1
\tps-t1 = ResourceOldNormalMap.1
endif
""")
        self.apply()
        text = read_text(self.mod_root / "branch.ini")
        self.assertIn("ps-t0 = ResourceOldNormalMap.0", text)
        self.assertIn("ps-t1 = ResourceOldDiffuse.0", text)
        self.assertIn("ps-t0 = ResourceOldNormalMap.1", text)
        self.assertIn("ps-t1 = ResourceOldDiffuse.1", text)
        self.assertEqual(text.count(ORFIX), 1)

    def test_already_normalized_not_touched(self):
        self.write("main.ini", CLEAN_MAIN)
        actions = self.plan()
        self.assertEqual([a for a in actions if a.rule == "TEX-SLOT"], [])

    def test_existing_orfix_run_not_duplicated(self):
        self.write("old.ini", f"""[TextureOverrideOldPosition]
hash = 12345678
run = CommandListOldPosition

[CommandListOldPosition]
ps-t0 = ResourceOldDiffuse.0
ps-t1 = ResourceOldNormalMap.0
{ORFIX}
""")
        self.apply()
        text = read_text(self.mod_root / "old.ini")
        self.assertEqual(text.count(ORFIX), 1)
        self.assertIn("ps-t0 = ResourceOldNormalMap.0", text)

    def test_lightmap_without_t2_warns(self):
        self.write("lm.ini", """[TextureOverrideLm]
hash = 12345678

[CommandListLm]
vb0 = ResourceLmPosition.0
ps-t0 = ResourceLmNormalMap.0
ps-t1 = ResourceLmDiffuse.0
ps-t3 = ResourceLmLightMap.0
""")
        actions = self.plan()
        warns = [a for a in actions if a.rule == "TEX-SLOT" and a.severity == "warn"]
        self.assertTrue(any("LightMap" in a.title for a in warns))
        self.assertFalse(any(a.severity == "fix" for a in actions if a.rule == "TEX-SLOT"))


class TestIniDup(InifixesTestBase):
    def test_identical_duplicate_disabled(self):
        self.write("main.ini", CLEAN_MAIN)
        self.write("dup.ini", CLEAN_MAIN)
        actions = self.plan()
        fixes = [a for a in actions if a.rule == "INI-DUP" and a.severity == "fix"]
        self.assertEqual(len(fixes), 1)
        self.assertEqual(fixes[0].files, ["dup.ini"])
        self.assertIn("重复 INI 检测到", fixes[0].title)

        self.apply()
        self.assertFalse((self.mod_root / "dup.ini").exists())
        self.assertTrue((self.mod_root / "DISABLED_dup.ini").exists())
        self.assertTrue((self.mod_root / "main.ini").exists())
        # 备份的是原 dup.ini
        self.assertTrue(list(self.backup_dir.rglob("dup.ini")))
        # 幂等
        self.assertEqual([a for a in self.plan() if a.rule == "INI-DUP" and a.severity == "fix"], [])
        # 回滚恢复
        restore_backup(self.backup_dir, self.mod_root)
        self.assertTrue((self.mod_root / "dup.ini").exists())
        self.assertIn("hash = 226f076e", read_text(self.mod_root / "dup.ini"))

    def test_different_content_same_hash_warns_only(self):
        a = self.write("a.ini", CLEAN_MAIN)
        b = self.write("b.ini", CLEAN_MAIN.replace("stride = 40", "stride = 44"))
        actions = self.plan()
        dup = [x for x in actions if x.rule == "INI-DUP"]
        self.assertEqual(len(dup), 1)
        self.assertEqual(dup[0].severity, "warn")
        self.assertIn("抢同一模型 hash", dup[0].title)
        self.assertEqual(sorted(dup[0].files), ["a.ini", "b.ini"])

        self.apply()
        self.assertTrue(a.exists() and b.exists())
        self.assertFalse(list(self.mod_root.glob("DISABLED_*")))

    def test_layered_toggle_and_help_not_flagged(self):
        self.write("Nahida.ini", CLEAN_MAIN.replace("226f076e", "7106f05d"))
        self.write("toggle.ini", """[TextureOverrideNahidaPosition]
hash = 7106f05d
$active = 1
match_priority = 1
""")
        self.write("help.ini", """[KeyHelp]
key = F1
post $help = 1

[TextureOverrideNahidaPosition]
hash = 7106f05d
$active = 1
match_priority = 100
""")
        actions = self.plan()
        self.assertEqual([a for a in actions if a.rule == "INI-DUP"], [])

    def test_single_ini_multi_section_same_hash_not_flagged(self):
        self.write("body.ini", f"""[TextureOverrideBody]
hash = 7106f05d
run = CommandListBody

[TextureOverrideHead]
hash = 7106f05d
run = CommandListHead

[CommandListBody]
vb0 = ResourceP.0
ps-t0 = ResourceN.0
ps-t1 = ResourceD.0

[CommandListHead]
vb0 = ResourceP.1
ps-t0 = ResourceN.1
ps-t1 = ResourceD.1
""")
        actions = self.plan()
        self.assertEqual([a for a in actions if a.rule == "INI-DUP"], [])


class TestPathFix(InifixesTestBase):
    def test_mixed_separators_fixed(self):
        self.write("p.ini", """[ResourceP]
type = Buffer
stride = 40
filename = .\\subdir/MixedPosition.buf ; 位置数据
include = .\\subdir/extra.ini
""")
        actions = self.plan()
        fixes = [a for a in actions if a.rule == "PATH-FIX" and a.severity == "fix"]
        self.assertEqual(len(fixes), 2)

        self.apply()
        text = read_text(self.mod_root / "p.ini")
        self.assertIn("filename = ./subdir/MixedPosition.buf ; 位置数据", text)
        self.assertIn("include = ./subdir/extra.ini", text)
        self.assertEqual([a for a in self.plan() if a.rule == "PATH-FIX"], [])

    def test_clean_paths_untouched(self):
        self.write("main.ini", CLEAN_MAIN)
        self.write("win.ini", "[ResourceX]\nfilename = .\\subdir\\X.buf\n")
        actions = self.plan()
        self.assertEqual([a for a in actions if a.rule == "PATH-FIX"], [])


class TestCleanAndOld(InifixesTestBase):
    def test_empty_ini_warns(self):
        self.write("empty.ini", "")
        actions = self.plan()
        clean = [a for a in actions if a.rule == "INI-CLEAN"]
        self.assertTrue(any("空 INI 文件" in a.title and a.severity == "warn" for a in clean))

    def test_comment_only_ini_warns(self):
        self.write("comments.ini", "; only a comment\n")
        actions = self.plan()
        clean = [a for a in actions if a.rule == "INI-CLEAN"]
        self.assertTrue(any("无 section" in a.title for a in clean))

    def test_duplicate_section_warns(self):
        self.write("dupsec.ini", "[KeyA]\nkey = F1\n\n[KeyA]\nkey = F2\n")
        actions = self.plan()
        clean = [a for a in actions if a.rule == "INI-CLEAN"]
        self.assertTrue(any("重复 section" in a.title and "KeyA" in a.detail for a in clean))

    def test_old_shaderregex_warns(self):
        self.write("old_shader.ini", "[ShaderRegexLegacy]\nshader_model = ps_5_0\n")
        actions = self.plan()
        old = [a for a in actions if a.rule == "TEX-OLD"]
        self.assertEqual(len(old), 1)
        self.assertEqual(old[0].severity, "warn")

    def test_disabled_ini_skipped(self):
        self.write("DISABLED_old.ini", """[CommandListX]
ps-t0 = ResourceOldDiffuse.0
ps-t1 = ResourceOldNormalMap.0
""")
        actions = self.plan()
        self.assertFalse(any("DISABLED_old.ini" in a.detail for a in actions))

    def test_apply_does_not_touch_warn_only_mod(self):
        self.write("bad.ini", "; nothing\n")
        self.write("old_shader.ini", "[ShaderRegexLegacy]\nshader_model = ps_5_0\n")
        before = {p.name: p.read_text(encoding="utf-8") for p in self.mod_root.glob("*.ini")}
        applied = self.apply()
        self.assertFalse(any(a.applied for a in applied))
        after = {p.name: p.read_text(encoding="utf-8") for p in self.mod_root.glob("*.ini")}
        self.assertEqual(before, after)
        self.assertFalse(list(self.mod_root.glob("DISABLED_*")))
        # warn 仍被带出给报告
        self.assertTrue(any(a.rule == "INI-CLEAN" and a.severity == "warn" for a in applied))


class TestApplySafety(InifixesTestBase):
    def test_idempotent_double_apply(self):
        self.write("old.ini", """[CommandListOld]
ps-t0 = ResourceOldDiffuse.0
ps-t1 = ResourceOldNormalMap.0
""")
        first = self.apply()
        self.assertTrue(any(a.applied for a in first))
        second = self.apply()
        self.assertFalse(any(a.applied for a in second))
        self.assertEqual(read_text(self.mod_root / "old.ini").count(ORFIX), 1)

    def test_line_endings_preserved(self):
        p = self.mod_root / "crlf.ini"
        p.write_bytes(b"[CommandListOld]\r\nps-t0 = ResourceOldDiffuse.0\r\nps-t1 = ResourceOldNormalMap.0\r\n")
        self.apply()
        raw = p.read_bytes()
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))  # 没有裸 \n，仍为 CRLF
        text = read_text(p)
        self.assertIn("ps-t0 = ResourceOldNormalMap.0", text)
        self.assertIn(ORFIX, text)


if __name__ == "__main__":
    unittest.main()
