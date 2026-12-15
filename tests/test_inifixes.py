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
NNFIX = "run = CommandList\\global\\ORFix\\NNFix"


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


class TestOrfixMissing(InifixesTestBase):
    """缺少 ORFix / NNFix 调用（旧槽位/新槽位）→ 自动补；Genshin 6.1+ 贴图错位/变绿的核心修复。"""

    def write_lib(self):
        lib = self.temp_dir / "BufferValues" / "ORFix.ini"
        lib.parent.mkdir(parents=True, exist_ok=True)
        lib.write_text("namespace = global\\ORFix\n[CommandListORFix]\n", encoding="utf-8")

    def test_old_two_slot_commandlist_adds_nnfix(self):
        self.write_lib()
        self.write("merged.ini", """[TextureOverrideKleeHead]
hash = 073c71f5
match_first_index = 0
run = CommandListKleeHead

[CommandListKleeHead]
if $swapvar == 0
\tib = ResourceKleeHeadIB.0
\tps-t0 = ResourceKleeHeadDiffuse.0
\tps-t1 = ResourceKleeHeadLightMap.0
\tps-t2 = ResourceKleeHeadShadowRamp.0
endif

[CommandListKleeFaceHeadDiffuse]
ps-t0 = ResourceKleeFaceHeadDiffuse.0
""")
        actions = self.plan()
        miss = [a for a in actions if a.rule == "ORFIX-MISS"]
        self.assertEqual(len(miss), 1)
        self.assertEqual(miss[0].severity, "fix")
        self.assertIn("CommandListKleeHead", miss[0].title)
        self.assertIn("NNFix", miss[0].title)
        # face 段不补
        self.assertFalse(any("Face" in a.title for a in miss))

        applied = self.apply()
        self.assertTrue(any(a.rule == "ORFIX-MISS" and a.applied for a in applied))
        text = read_text(self.mod_root / "merged.ini")
        self.assertEqual(text.count(NNFIX), 1)
        # 分支内就地补：在最后一条 ps-t 之后、endif 之前（保持分支缩进）
        lines = text.splitlines()
        idx_nnf = next(i for i, l in enumerate(lines) if NNFIX in l)
        idx_endif = next(i for i, l in enumerate(lines) if l.strip() == "endif")
        idx_t2 = next(i for i, l in enumerate(lines) if "ShadowRamp" in l)
        self.assertLess(idx_t2, idx_nnf)
        self.assertLess(idx_nnf, idx_endif)
        self.assertEqual(lines[idx_nnf], "\t" + NNFIX)
        self.assertIn("ps-t2 = ResourceKleeHeadShadowRamp.0", text)
        # 不往 face 段加
        face_part = text.split("[CommandListKleeFaceHeadDiffuse]")[1]
        self.assertNotIn("NNFix", face_part)
        # 备份保留原内容
        baks = list(self.backup_dir.rglob("merged.ini"))
        self.assertEqual(len(baks), 1)
        self.assertNotIn("NNFix", read_text(baks[0]))
        # 幂等
        self.assertEqual([a for a in self.plan() if a.rule == "ORFIX-MISS" and a.severity == "fix"], [])
        # 再次 apply 不再修改
        self.assertFalse(any(a.applied for a in self.apply()))
        self.assertEqual(read_text(self.mod_root / "merged.ini").count(NNFIX), 1)

    def test_inline_texture_override_insert_before_drawindexed(self):
        self.write_lib()
        self.write("inline.ini", """[TextureOverrideOldHead]
hash = 12345678
match_first_index = 0
ib = ResourceOldHeadIB
ps-t0 = ResourceOldHeadDiffuse
ps-t1 = ResourceOldHeadLightMap
drawindexed = 100, 0, 0
""")
        self.apply()
        lines = read_text(self.mod_root / "inline.ini").splitlines()
        i_run = next(i for i, l in enumerate(lines) if l.strip() == NNFIX)
        i_draw = next(i for i, l in enumerate(lines) if l.strip().startswith("drawindexed"))
        i_t1 = next(i for i, l in enumerate(lines) if "LightMap" in l)
        self.assertLess(i_t1, i_run)
        self.assertLess(i_run, i_draw)

    def test_new_slots_missing_orfix_adds_orfix(self):
        self.write_lib()
        self.write("navia.ini", """[TextureOverrideNaviaHead]
hash = 12345678
match_first_index = 0
run = CommandListNaviaHead

[CommandListNaviaHead]
if $swapvar == 0
\tib = ResourceNaviaHeadIB.0
\tps-t0 = ResourceNaviaHeadNormalMap.0
\tps-t1 = ResourceNaviaHeadDiffuse.0
\tps-t2 = ResourceNaviaHeadLightMap.0
else if $swapvar == 1
\tib = ResourceNaviaHeadIB.1
\tps-t0 = ResourceNaviaHeadNormalMap.1
\tps-t1 = ResourceNaviaHeadDiffuse.1
\tps-t2 = ResourceNaviaHeadLightMap.1
endif

[CommandListNaviaFaceHeadDiffuse]
ib = ResourceNaviaFaceIB.0
ps-t0 = ResourceNaviaFaceHeadDiffuse.0
""")
        actions = [a for a in self.plan() if a.rule == "ORFIX-MISS"]
        self.assertEqual(len(actions), 1)
        self.assertIn("ORFix", actions[0].title.replace("NNFix", ""))
        self.assertNotIn("NNFix", actions[0].title)
        self.apply()
        text = read_text(self.mod_root / "navia.ini")
        self.assertNotIn(NNFIX, text)
        # 每个分支各自补一条（都在 face 段之前；在各自最后一条 ps-t 之后）
        lines = text.splitlines()
        i_face = next(i for i, l in enumerate(lines) if l.strip() == "[CommandListNaviaFaceHeadDiffuse]")
        run_rows = [i for i, l in enumerate(lines) if l.strip() == ORFIX]
        self.assertEqual(len(run_rows), 2)
        self.assertTrue(all(i < i_face for i in run_rows))
        self.assertTrue(lines[run_rows[0] - 1].strip().startswith("ps-t2 = ResourceNaviaHeadLightMap.0"))
        self.assertTrue(lines[run_rows[1] - 1].strip().startswith("ps-t2 = ResourceNaviaHeadLightMap.1"))
        self.assertEqual([a for a in self.plan() if a.rule == "ORFIX-MISS" and a.severity == "fix"], [])

    def test_existing_orfix_nnfix_settextures_skipped(self):
        self.write_lib()
        self.write("ok.ini", f"""[CommandListA]
ib = ResourceAIB
ps-t0 = ResourceADiffuse
ps-t1 = ResourceALightMap
{NNFIX}

[CommandListB]
ib = ResourceBIB
ps-t0 = ResourceBNormalMap
ps-t1 = ResourceBDiffuse
{ORFIX}

[CommandListC]
ib = ResourceCIB
ps-t0 = ResourceCDiffuse
ps-t1 = ResourceCLightMap
run = CommandList\\GIMI\\SetTextures
""")
        actions = self.plan()
        self.assertEqual([a for a in actions if a.rule == "ORFIX-MISS" and a.severity == "fix"], [])

    def test_no_orfix_library_warns_only(self):
        self.write("old.ini", """[TextureOverrideOldHead]
hash = 12345678
match_first_index = 0
ib = ResourceOldHeadIB
ps-t0 = ResourceOldHeadDiffuse
ps-t1 = ResourceOldHeadLightMap
drawindexed = 100, 0, 0
""")
        actions = self.plan()
        miss = [a for a in actions if a.rule == "ORFIX-MISS"]
        self.assertEqual(len(miss), 1)
        self.assertEqual(miss[0].severity, "warn")
        self.assertIn("缺少 ORFix 全局库", miss[0].title)
        before = read_text(self.mod_root / "old.ini")
        self.apply()
        self.assertEqual(read_text(self.mod_root / "old.ini"), before)
        self.assertFalse((self.mod_root / "old.ini").with_name("old.ini").stat().st_size == 0)

    def test_library_ini_inside_mod_skipped(self):
        self.write_lib()
        self.write("ORFix.ini", """namespace = global\\ORFix
[CommandListORFix]
ib = ResourceFakeIB
ps-t0 = ResourceFakeDiffuse
ps-t1 = ResourceFakeLightMap
""")
        actions = self.plan()
        self.assertEqual([a for a in actions if a.rule == "ORFIX-MISS"], [])

    def test_legacy_swapped_handled_by_tex_slot_not_orfix_miss(self):
        self.write_lib()
        self.write("swapped.ini", """[TextureOverrideXxxHead]
hash = 12345678
match_first_index = 0
run = CommandListXxxHead

[CommandListXxxHead]
ib = ResourceXxxHeadIB.0
ps-t0 = ResourceXxxHeadDiffuse.0
ps-t1 = ResourceXxxHeadNormalMap.0
""")
        actions = self.plan()
        self.assertEqual([a for a in actions if a.rule == "ORFIX-MISS" and a.severity == "fix"], [])
        self.assertTrue(any(a.rule == "TEX-SLOT" and a.severity == "fix" for a in actions))
        self.apply()
        text = read_text(self.mod_root / "swapped.ini")
        self.assertIn(ORFIX, text)
        self.assertNotIn(NNFIX, text)
        self.assertIn("ps-t0 = ResourceXxxHeadNormalMap.0", text)
        self.assertEqual([a for a in self.plan() if a.rule == "ORFIX-MISS" and a.severity == "fix"], [])

    def test_crlf_and_indent_preserved(self):
        self.write_lib()
        p = self.mod_root / "crlf.ini"
        p.write_bytes(
            b"[TextureOverrideOldHead]\r\nhash = 12345678\r\nmatch_first_index = 0\r\n"
            b"ib = ResourceOldHeadIB\r\nps-t0 = ResourceOldHeadDiffuse\r\n"
            b"ps-t1 = ResourceOldHeadLightMap\r\n\tdrawindexed = 100, 0, 0\r\n"
        )
        self.apply()
        raw = p.read_bytes()
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        text = read_text(p)
        self.assertIn("\t" + NNFIX, text)



    def test_multi_branch_mixed_styles_each_branch_fixed(self):
        # 类似新导入的多形态包：同一段里「纯绑定」分支与「已自带 ORFix + draw」分支混排，
        # 必须把纯绑定分支也补满，否则切到对应形态时 ORFix 没执行 → 发绿。
        self.write_lib()
        self.write("nahida.ini", f"""[TextureOverrideNahidaHead]
hash = 9b13c166
match_first_index = 0
run = CommandListNahidaHead

[CommandListNahidaHead]
if $swapvar == 0
\tib = ResourceNahidaHeadIB.0
\tps-t0 = ResourceNahidaHeadNormalMap.0
\tps-t1 = ResourceNahidaHeadDiffuse.0
\tps-t2 = ResourceNahidaHeadLightMap.0
else if $swapvar == 1
\tib = ResourceNahidaHeadIB.1
\tps-t0 = ResourceNahidaHeadNormalMap.1
\tps-t1 = ResourceNahidaHeadDiffuse.1
\tps-t2 = ResourceNahidaHeadLightMap.1
else if $swapvar == 2
\tib = ResourceNahidaHeadIB.2
\tps-t0 = ResourceNahidaHeadNormalMap.2
\tps-t1 = ResourceNahidaHeadDiffuse.2
\tps-t2 = ResourceNahidaHeadLightMap.2
\tps-t69 = null
\t{ORFIX}
\tdrawindexed = 924, 31359, 0
endif
""")
        actions = [a for a in self.plan() if a.rule == "ORFIX-MISS"]
        self.assertEqual(len(actions), 1)
        self.apply()
        text = read_text(self.mod_root / "nahida.ini")
        lines = text.splitlines()
        rows = [i for i, l in enumerate(lines) if l.strip() == ORFIX]
        self.assertEqual(len(rows), 3)
        # 分支 0/1 各补在 ps-t2 之后
        self.assertTrue(lines[rows[0] - 1].strip().startswith("ps-t2 = ResourceNahidaHeadLightMap.0"))
        self.assertTrue(lines[rows[1] - 1].strip().startswith("ps-t2 = ResourceNahidaHeadLightMap.1"))
        self.assertEqual(lines[rows[1] + 1].strip(), "else if $swapvar == 2")
        # 分支 2 原有 ORFix 不动、不重复
        self.assertEqual(lines[rows[2] - 1].strip(), "ps-t69 = null")
        self.assertEqual(lines[rows[2] + 1].strip(), "drawindexed = 924, 31359, 0")
        # 幂等
        self.assertEqual([a for a in self.plan() if a.rule == "ORFIX-MISS" and a.severity == "fix"], [])

    def test_tail_orfix_with_branch_run_and_tail_removed(self):
        # 类似 BB 段：纯绑分支 + 带 run CommandList 的分支 + endif 后尾巴 ORFix
        # → 每个分支内就地补（在 run 之前），并删掉顶层尾巴（否则二次调用把槽位对调回去）
        self.write_lib()
        self.write("bb.ini", f"""[TextureOverrideNahidaBB]
hash = 9b13c166
match_first_index = 0
run = CommandListNahidaBB

[CommandListNahidaBB]
if $swapvar == 0
\tib = ResourceNahidaBBIB.0
\tps-t0 = ResourceNahidaBBNormalMap.0
\tps-t1 = ResourceNahidaBBDiffuse.0
\tps-t2 = ResourceNahidaBBLightMap.0
\trun = CustomShaderTransparency
else if $swapvar == 1
\tib = ResourceNahidaBBIB.1
\tps-t0 = ResourceNahidaBBNormalMap.1
\tps-t1 = ResourceNahidaBBDiffuse.1
\tps-t2 = ResourceNahidaBBLightMap.1
endif
{ORFIX}
""")
        actions = [a for a in self.plan() if a.rule == "ORFIX-MISS"]
        self.assertEqual(len(actions), 1)
        self.apply()
        text = read_text(self.mod_root / "bb.ini")
        lines = text.splitlines()
        rows = [i for i, l in enumerate(lines) if l.strip() == ORFIX]
        self.assertEqual(len(rows), 2)
        # 分支 0：ORFix 在 run = CustomShaderTransparency 之前
        self.assertEqual(lines[rows[0] + 1].strip(), "run = CustomShaderTransparency")
        self.assertTrue(lines[rows[0] - 1].strip().startswith("ps-t2 = ResourceNahidaBBLightMap.0"))
        # 分支 1：ORFix 在 ps-t2 之后、endif 之前
        self.assertTrue(lines[rows[1] - 1].strip().startswith("ps-t2 = ResourceNahidaBBLightMap.1"))
        self.assertEqual(lines[rows[1] + 1].strip(), "endif")
        # 顶层尾巴被删除（两行里不再有 ORFix 尾巴）
        self.assertNotIn(ORFIX, [l.strip() for l in lines[-1:]])
        # 幂等
        self.assertEqual([a for a in self.plan() if a.rule == "ORFIX-MISS" and a.severity == "fix"], [])

    def test_tail_orfix_on_bind_only_branches_preserved(self):
        # Klee / fnn 型：分支只绑 ps-t，draw 由 IB CommandList 出，ORFix 放在 endif 之后 → 保持不动
        self.write_lib()
        self.write("klee.ini", f"""[TextureOverrideKleeHead]
hash = 073c71f5
match_first_index = 0
run = CommandListKleeHead

[TextureOverrideKleeIB]
hash = 073c71f5
run = CommandListKleeIB

[CommandListKleeHead]
if $swapvar == 0
\tib = ResourceKleeHeadIB.0
\tps-t0 = ResourceKleeHeadDiffuse.0
\tps-t1 = ResourceKleeHeadLightMap.0
else if $swapvar == 1
\tib = ResourceKleeHeadIB.1
\tps-t0 = ResourceKleeHeadDiffuse.1
\tps-t1 = ResourceKleeHeadLightMap.1
endif
{NNFIX}

[CommandListKleeIB]
if $swapvar == 0
\thandling = skip
\tdrawindexed = auto
endif
""")
        self.assertEqual([a for a in self.plan() if a.rule == "ORFIX-MISS"], [])
        before = read_text(self.mod_root / "klee.ini")
        self.apply()
        self.assertEqual(read_text(self.mod_root / "klee.ini"), before)

    def test_inline_ps_only_override_inside_if_gets_nnfix(self):
        # 内联覆盖只绑定（不 draw），包在 if 里，draw 由 IB 覆盖出 → 在 if 分支内、最后一条 ps-t 之后补 NNFix
        self.write_lib()
        self.write("water.ini", """[TextureOverrideWaterBladeHead]
hash = 15538e6d
match_first_index = 0
if $foulLegacy == 1
\tib = ResourceWaterBladeHeadIB
\tps-t0 = ResourceWaterBladeHeadDiffuse
\tps-t1 = ResourceWaterBladeHeadLightMap
endif
""")
        actions = [a for a in self.plan() if a.rule == "ORFIX-MISS"]
        self.assertEqual(len(actions), 1)
        self.assertIn("NNFix", actions[0].title)
        self.apply()
        lines = read_text(self.mod_root / "water.ini").splitlines()
        rows = [i for i, l in enumerate(lines) if l.strip() == NNFIX]
        self.assertEqual(len(rows), 1)
        self.assertEqual(lines[rows[0] - 1].strip(), "ps-t1 = ResourceWaterBladeHeadLightMap")
        self.assertEqual(lines[rows[0] + 1].strip(), "endif")
        self.assertEqual(lines[rows[0]], "\t" + NNFIX)
        self.assertEqual([a for a in self.plan() if a.rule == "ORFIX-MISS" and a.severity == "fix"], [])

    def test_inline_override_with_foreign_run_not_flagged(self):
        # 效应节：ps-t 绑定 + ib + run = CommandList\TexFx\T.0（外部命令）→ 不自动补
        self.write_lib()
        self.write("halo.ini", """[TextureOverrideJinniHead]
hash = abcdef01
if $active == 1
\tib = ResourceJinniHeadIB
\tps-t0 = ResourceJinniHeadDiffuse
\tps-t1 = ResourceJinniHeadLightMap
\tps-t70 = ResourceJinniHeadOutline
\trun = CommandList\\TexFx\\T.0
endif
""")
        actions = [a for a in self.plan() if a.rule == "ORFIX-MISS"]
        self.assertEqual(actions, [])

    def test_commandlist_already_covered_by_override_not_double_added(self):
        # 类似 ImmersiveTartaglia：TextureOverride 里已经写了 run = ...\NNFix，
        # 它调用的 CommandList 不应再补一遍（否则连续两次 NNFix 会把槽位再对调回去）
        self.write_lib()
        self.write("tartaglia.ini", """[TextureOverrideChildeHead]
hash = 531d9358
match_first_index = 0
run = CommandListChildeHead
run = CommandList\\global\\ORFix\\NNFix

[CommandListChildeHead]
if $swapvar == 0
\tib = ResourceChildeHeadIB.0
\tps-t0 = ResourceChildeHeadDiffuse.0
\tps-t1 = ResourceChildeHeadLightMap.0
endif

[TextureOverrideChildeBody]
hash = 531d9358
match_first_index = 9261
run = CommandListChildeBody
run = CommandList\\global\\ORFix\\NNFix

[CommandListChildeBody]
ib = ResourceChildeBodyIB.0
ps-t0 = ResourceChildeBodyDiffuse.0
ps-t1 = ResourceChildeBodyLightMap.0
""")
        miss = [a for a in self.plan() if a.rule == "ORFIX-MISS"]
        self.assertEqual(miss, [])

        # 同样旧槽位、但调用方没有补过 NNFix 的段仍会被补
        self.write("uncovered.ini", """[TextureOverrideChildeScarf]
hash = d7dd3b5f
match_first_index = 0
run = CommandListChildeScarf

[CommandListChildeScarf]
ib = ResourceChildeScarfIB.0
ps-t0 = ResourceChildeScarfDiffuse.0
ps-t1 = ResourceChildeScarfLightMap.0
""")
        miss2 = [a for a in self.plan() if a.rule == "ORFIX-MISS"]
        self.assertEqual(len(miss2), 1)
        self.assertIn("CommandListChildeScarf", miss2[0].title)
        # apply 后也不会重复插到 tartaglia.ini 里
        self.apply()
        text = read_text(self.mod_root / "tartaglia.ini")
        self.assertEqual(text.count(NNFIX), 2)
        scarf = read_text(self.mod_root / "uncovered.ini")
        self.assertEqual(scarf.count(NNFIX), 1)

    def test_texfx_ps_t69_after_existing_orfix_not_flagged(self):
        # 类似 Sandrone：新版槽位 + 已经有一条 ORFix，之后才绑 ps-t69（TexFx）再 run TexFx
        # ps-t69 不是材质槽，不能让它把 ORFix 挤到「最后 ps-t」之前 → 不应再补一条
        self.write_lib()
        self.write("sandrone.ini", """[TextureOverrideSandroneA]
hash = 73c8cae2
match_first_index = 0
ib = ResourceSandroneAIB
ps-t2 = ResourceSandroneALightMap
ps-t0 = ResourceSandroneANormalMap
ps-t1 = ResourceSandroneADiffuse
run = CommandList\\global\\ORFix\\ORFix
ps-t69 = ResourceTexfxmap
run = Commandlist\\TexFx\\T.0
drawindexed = 80859, 0, 0
""")
        actions = [a for a in self.plan() if a.rule in ("ORFIX-MISS", "ORFIX-DUP")]
        self.assertEqual(actions, [])
        before = read_text(self.mod_root / "sandrone.ini")
        self.apply()
        self.assertEqual(read_text(self.mod_root / "sandrone.ini"), before)

    def test_duplicate_orfix_removed(self):
        # 同一绑定组里连续两次 ORFix（中间只有 ps-t69）→ ORFIX-DUP 移除多余的那条（保留第一条）
        self.write_lib()
        self.write("sandrone.ini", """[TextureOverrideSandroneA]
hash = 73c8cae2
match_first_index = 0
ib = ResourceSandroneAIB
ps-t2 = ResourceSandroneALightMap
ps-t0 = ResourceSandroneANormalMap
ps-t1 = ResourceSandroneADiffuse
run = CommandList\\global\\ORFix\\ORFix
ps-t69 = ResourceTexfxmap
run = CommandList\\global\\ORFix\\ORFix
run = Commandlist\\TexFx\\T.0
drawindexed = 80859, 0, 0

[TextureOverrideSandroneD]
hash = 73c8cae2
match_first_index = 105087
ib = ResourceSandroneDIB
ps-t2 = ResourceSandroneDLightMap
ps-t0 = ResourceSandroneDNormalMap
ps-t1 = ResourceSandroneDDiffuse
run = CommandList\\global\\ORFix\\ORFix
drawindexed = 5796, 0, 0
""")
        dups = [a for a in self.plan() if a.rule == "ORFIX-DUP"]
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0].severity, "fix")
        self.assertIn("TextureOverrideSandroneA", dups[0].title)
        # 不应误报 ORFIX-MISS
        self.assertEqual([a for a in self.plan() if a.rule == "ORFIX-MISS"], [])

        applied = self.apply()
        self.assertTrue(any(a.rule == "ORFIX-DUP" and a.applied for a in applied))
        text = read_text(self.mod_root / "sandrone.ini")
        self.assertEqual(text.count(ORFIX), 2)  # A 剩 1 条 + D 的 1 条
        a_part = text.split("[TextureOverrideSandroneA]")[1].split("[TextureOverrideSandroneD]")[0]
        self.assertEqual(a_part.count(ORFIX), 1)
        lines = [l.strip() for l in a_part.splitlines()]
        idx_orfix = lines.index(ORFIX)
        idx_t69 = lines.index("ps-t69 = ResourceTexfxmap")
        self.assertLess(idx_orfix, idx_t69)  # 保留的是第一条
        # 备份保留原内容（两条 ORFix）
        baks = list(self.backup_dir.rglob("sandrone.ini"))
        self.assertEqual(len(baks), 1)
        self.assertEqual(read_text(baks[0]).count(ORFIX), 3)
        # 幂等
        self.assertEqual([a for a in self.plan() if a.rule in ("ORFIX-MISS", "ORFIX-DUP")], [])

    def test_nested_branch_orfix_per_branch_not_duplicate(self):
        # 嵌套 if 的两个分支各自带 ORFix（Kokomi / Wanderer 型）→ 不是重复，不应被清理
        self.write_lib()
        self.write("nested.ini", """[TextureOverrideKokomiBody]
hash = 1bc3490d
match_first_index = 0
run = CommandListKokomiBody

[CommandListKokomiBody]
if $swapvar == 0
	ib = ResourceKokomiBodyIB.0
	if $swapvartex == 0
	ps-t0 = ResourceKokomiBodyNormalMap.0
	ps-t1 = ResourceKokomiBodyDiffuse.0
	ps-t2 = ResourceKokomiBodyLightMap.0
	run = CommandList\\global\\ORFix\\ORFix
	drawindexed = auto
	else if $swapvartex == 1
	ps-t0 = ResourceKokomiBodyNormalMap.1
	ps-t1 = ResourceKokomiBodyDiffuse.1
	ps-t2 = ResourceKokomiBodyLightMap.1
	run = CommandList\\global\\ORFix\\ORFix
	drawindexed = auto
	endif
endif
""")
        self.assertEqual([a for a in self.plan() if a.rule in ("ORFIX-MISS", "ORFIX-DUP")], [])

    def test_texfx_without_orfix_inserts_before_texfx_run(self):
        # 没有 ORFix 的 TexFx 段落：插入点取最后一个材质 ps-t（ps-t1）之后，而不是 ps-t69 之后
        self.write_lib()
        self.write("texfx.ini", """[TextureOverrideSandroneA]
hash = 73c8cae2
match_first_index = 0
ib = ResourceSandroneAIB
ps-t2 = ResourceSandroneALightMap
ps-t0 = ResourceSandroneANormalMap
ps-t1 = ResourceSandroneADiffuse
ps-t69 = ResourceTexfxmap
run = Commandlist\\TexFx\\T.0
drawindexed = 80859, 0, 0
""")
        miss = [a for a in self.plan() if a.rule == "ORFIX-MISS"]
        self.assertEqual(len(miss), 1)
        self.assertIn("ORFix", miss[0].title)
        self.apply()
        text = read_text(self.mod_root / "texfx.ini")
        self.assertEqual(text.count(ORFIX), 1)
        lines = [l.strip() for l in text.splitlines()]
        idx_orfix = lines.index(ORFIX)
        idx_t1 = lines.index("ps-t1 = ResourceSandroneADiffuse")
        idx_t69 = lines.index("ps-t69 = ResourceTexfxmap")
        idx_texfx = next(i for i, l in enumerate(lines) if l.startswith("run = Commandlist\\TexFx"))
        self.assertLess(idx_t1, idx_orfix)
        self.assertLess(idx_orfix, idx_texfx)
        self.assertGreater(idx_t69, idx_t1)
        # 幂等
        self.assertEqual([a for a in self.plan() if a.rule in ("ORFIX-MISS", "ORFIX-DUP")], [])



if __name__ == "__main__":
    unittest.main()
