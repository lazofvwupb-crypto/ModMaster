"""orfix_bridge.py 模块测试：平法线兜底 + ORFix 桥接。"""
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modmaster import orfix_bridge as ob  # noqa: E402


def _make_mod(root: Path, ini_text: str, files: dict[str, bytes] | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "mod.ini").write_text(ini_text, encoding="utf-8")
    for name, data in (files or {}).items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


class TestFlatNormal(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bk = self.tmp / "backup"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dds_header_valid(self):
        data = ob.flat_normal_dds(4)
        self.assertEqual(data[:4], b"DDS ")
        self.assertEqual(len(data), 128 + 4 * 4 * 4)
        # height / width 位于 offset 12 / 16
        h, w = struct.unpack_from("<II", data, 12)
        self.assertEqual((h, w), (4, 4))
        # 像素为平坦法线 (128,128,255,255)
        self.assertEqual(data[128:132], bytes((0x80, 0x80, 0xFF, 0xFF)))

    def test_missing_normal_detected_and_created(self):
        ini = (
            "[TextureOverrideTestHead]\n"
            "hash = 0123456789abcdef\n"
            "ps-t0 = ResourceTestHeadNormalMap\n"
            "\n"
            "[ResourceTestHeadNormalMap]\n"
            "filename = TestHeadNormalMap.dds\n"
        )
        mod = _make_mod(self.tmp / "m1", ini)
        plans = ob.plan(mod)
        flat = [a for a in plans if a.rule == "ORFIX-FLATNORMAL"]
        self.assertEqual(len(flat), 1)
        self.assertEqual(flat[0].severity, "fix")
        self.assertFalse((mod / "TestHeadNormalMap.dds").exists())

        acts = ob.apply(mod, self.bk)
        flat_applied = [a for a in acts if a.rule == "ORFIX-FLATNORMAL" and a.applied]
        self.assertEqual(len(flat_applied), 1)
        target = mod / "TestHeadNormalMap.dds"
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes()[:4], b"DDS ")

        # 幂等：再 plan / apply 不再报缺法线
        self.assertEqual([a for a in ob.plan(mod) if a.rule == "ORFIX-FLATNORMAL"], [])
        self.assertEqual([a for a in ob.apply(mod, self.bk) if a.rule == "ORFIX-FLATNORMAL"], [])

    def test_missing_resource_section_appended_with_backup(self):
        ini = (
            "[TextureOverrideTestHead]\n"
            "hash = 0123456789abcdef\n"
            "ps-t0 = ResourceTestHeadNormalMap\n"
        )
        mod = _make_mod(self.tmp / "m2", ini)
        acts = ob.apply(mod, self.bk)
        self.assertTrue(any(a.rule == "ORFIX-FLATNORMAL" and a.applied for a in acts))
        self.assertTrue((mod / "TestHeadNormalMap.dds").is_file())
        text = (mod / "mod.ini").read_text(encoding="utf-8")
        self.assertIn("[ResourceTestHeadNormalMap]", text)
        self.assertIn("filename = TestHeadNormalMap.dds", text)
        # 备份里有原始 INI（未追加段）
        self.assertTrue((self.bk / "mod.ini").is_file())
        self.assertNotIn("[ResourceTestHeadNormalMap]", (self.bk / "mod.ini").read_text(encoding="utf-8"))

    def test_diffuse_missing_is_not_treated_as_normal(self):
        ini = (
            "[TextureOverrideTestHead]\n"
            "hash = 0123456789abcdef\n"
            "ps-t0 = ResourceTestHeadDiffuse\n"
            "\n"
            "[ResourceTestHeadDiffuse]\n"
            "filename = TestHeadDiffuse.dds\n"
        )
        mod = _make_mod(self.tmp / "m3", ini)
        self.assertEqual([a for a in ob.plan(mod) if a.rule == "ORFIX-FLATNORMAL"], [])

    def test_existing_normal_untouched(self):
        ini = (
            "[TextureOverrideTestHead]\n"
            "ps-t0 = ResourceTestHeadNormalMap\n"
            "\n"
            "[ResourceTestHeadNormalMap]\n"
            "filename = TestHeadNormalMap.dds\n"
        )
        orig = b"ORIGINAL-NORMAL-DATA"
        mod = _make_mod(self.tmp / "m4", ini, {"TestHeadNormalMap.dds": orig})
        self.assertEqual([a for a in ob.plan(mod) if a.rule == "ORFIX-FLATNORMAL"], [])
        ob.apply(mod, self.bk)
        self.assertEqual((mod / "TestHeadNormalMap.dds").read_bytes(), orig)


class TestOrfixBridge(unittest.TestCase):
    """真实调用内置 ORFix 的冒烟测试（不依赖真实 Mods 目录）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bk = self.tmp / "backup"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_plan_returns_actions_without_modifying(self):
        ini = (
            "[TextureOverrideTestBody]\n"
            "hash = 0123456789abcdef\n"
            "ps-t0 = ResourceTestBodyNormalMap\n"
            "ps-t1 = ResourceTestBodyDiffuse\n"
            "\n"
            "[ResourceTestBodyNormalMap]\n"
            "filename = TestBodyNormalMap.dds\n"
            "\n"
            "[ResourceTestBodyDiffuse]\n"
            "filename = TestBodyDiffuse.dds\n"
        )
        mod = _make_mod(self.tmp / "b1", ini, {
            "TestBodyNormalMap.dds": ob.flat_normal_dds(4),
            "TestBodyDiffuse.dds": b"DIFFUSE",
        })
        before = (mod / "mod.ini").read_bytes()
        actions = ob.plan(mod)
        self.assertIsInstance(actions, list)
        self.assertTrue(any(a.rule in ("ORFIX-INFO", "ORFIX-ERR") for a in actions))
        self.assertEqual((mod / "mod.ini").read_bytes(), before)
        # 环境噪声告警不应出现在 Action 里
        for a in actions:
            self.assertNotIn("全局库", a.detail or "")
            self.assertNotIn("指纹库 revision", a.title or "")

    def test_apply_returns_actions_and_rollback_dict(self):
        ini = (
            "[TextureOverrideTestBody]\n"
            "hash = 0123456789abcdef\n"
            "ps-t0 = ResourceTestBodyNormalMap\n"
            "\n"
            "[ResourceTestBodyNormalMap]\n"
            "filename = TestBodyNormalMap.dds\n"
        )
        mod = _make_mod(self.tmp / "b2", ini, {"TestBodyNormalMap.dds": ob.flat_normal_dds(4)})
        actions = ob.apply(mod, self.bk)
        self.assertIsInstance(actions, list)
        for a in actions:
            self.assertEqual(a.kind, "orfix")
        # 即使 ORFix 没有可修复项，也不应抛异常；INI 内容保持不变（无候选时）
        self.assertEqual((mod / "mod.ini").read_text(encoding="utf-8"), ini)
        res = ob.rollback(mod)
        self.assertIn("ok", res)
        self.assertIn("message", res)


if __name__ == "__main__":
    unittest.main(verbosity=2)
