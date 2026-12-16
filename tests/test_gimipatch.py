"""gimipatch 自测：GIMI 加载器顶点上限检测 / 扩容 / 恢复 与 超限 Mod 检测。

运行：
    & 'D:\\GenshinPS\\tools\\venv\\Scripts\\python.exe' 'D:\\GenshinPS\\ModMaster\\tests\\test_gimipatch.py'
全部写入都发生在 work/test_gimi_* 临时目录，不触碰真实 GIMI\\d3d11.dll。
"""
from __future__ import annotations

import shutil
import struct
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modmaster import config, gimipatch, pipeline  # noqa: E402

_WORK_ROOT = config.WORK_DIR


def _make_dir(name: str) -> Path:
    base = _WORK_ROOT / f"test_gimi_{name}_{int(time.time() * 1000) % 100000}"
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _fake_dll(limit_bytes: int) -> bytes:
    """构造带 `mov dword ptr [r11], imm32`（41 c7 03 <imm32>）的假 DLL。"""
    return b"\x00" * 64 + b"\x41\xc7\x03" + struct.pack("<I", limit_bytes) + b"\x00" * 64


class TestLoaderPatch(unittest.TestCase):
    def setUp(self) -> None:
        self.base = _make_dir("loader")
        self.gd = self.base / "GIMI"
        self.gd.mkdir()
        self.raw = _fake_dll(gimipatch.GIMI_LEGACY_LIMIT_BYTES)
        (self.gd / "d3d11.dll").write_bytes(self.raw)

    def tearDown(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)

    def test_status_legacy(self) -> None:
        st = gimipatch.loader_status(self.gd)
        self.assertEqual(st["state"], "legacy")
        self.assertEqual(st["limit_bytes"], 8_800_000)
        self.assertEqual(st["limit_vertices"], 220_000)
        self.assertEqual(st["offset"], 64 + 3)
        self.assertFalse(st["backup_exists"])
        self.assertIn("8.8MB", st["message"])

    def test_missing_dll(self) -> None:
        st = gimipatch.loader_status(self.base / "nope")
        self.assertEqual(st["state"], "missing")
        res = gimipatch.patch_loader(self.base / "nope")
        self.assertFalse(res["ok"])
        self.assertFalse(res["changed"])

    def test_unknown_dll(self) -> None:
        (self.gd / "d3d11.dll").write_bytes(b"\x00" * 128)
        st = gimipatch.loader_status(self.gd)
        self.assertEqual(st["state"], "unknown")
        res = gimipatch.patch_loader(self.gd)
        self.assertFalse(res["ok"])
        self.assertFalse(res["changed"])

    def test_patch_backup_and_idempotent(self) -> None:
        res = gimipatch.patch_loader(self.gd)
        self.assertTrue(res["ok"])
        self.assertTrue(res["changed"])
        st = gimipatch.loader_status(self.gd)
        self.assertEqual(st["state"], "raised")
        self.assertEqual(st["limit_bytes"], 15_200_000)
        self.assertEqual(st["limit_vertices"], 380_000)
        bak = self.gd / gimipatch.BACKUP_NAME
        self.assertTrue(bak.is_file())
        self.assertEqual(bak.read_bytes(), self.raw)
        # 第二次：幂等
        res2 = gimipatch.patch_loader(self.gd)
        self.assertTrue(res2["ok"])
        self.assertFalse(res2["changed"])
        # 备份不被覆盖
        self.assertEqual(bak.read_bytes(), self.raw)

    def test_restore_from_backup(self) -> None:
        gimipatch.patch_loader(self.gd)
        res = gimipatch.restore_loader(self.gd)
        self.assertTrue(res["ok"])
        self.assertTrue(res["changed"])
        self.assertEqual((self.gd / "d3d11.dll").read_bytes(), self.raw)
        self.assertEqual(gimipatch.loader_status(self.gd)["state"], "legacy")
        # 已是原版：恢复为幂等
        res2 = gimipatch.restore_loader(self.gd)
        self.assertTrue(res2["ok"])
        self.assertFalse(res2["changed"])

    def test_restore_reverse_without_backup(self) -> None:
        gimipatch.patch_loader(self.gd)
        (self.gd / gimipatch.BACKUP_NAME).unlink()
        res = gimipatch.restore_loader(self.gd)
        self.assertTrue(res["ok"])
        self.assertEqual((self.gd / "d3d11.dll").read_bytes(), self.raw)

    def test_patch_without_context_prefix(self) -> None:
        (self.gd / "d3d11.dll").write_bytes(b"\x00" * 32 + struct.pack("<I", gimipatch.GIMI_LEGACY_LIMIT_BYTES) + b"\x00" * 32)
        res = gimipatch.patch_loader(self.gd)
        self.assertTrue(res["ok"])
        self.assertEqual(gimipatch.loader_status(self.gd)["state"], "raised")


class TestVertexInfo(unittest.TestCase):
    def setUp(self) -> None:
        self.base = _make_dir("vinfo")
        self.mods = self.base / "Mods"
        self.mods.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)

    def _mod(self, name: str, ini: str, files: dict[str, int] | None = None) -> Path:
        d = self.mods / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "Mod.ini").write_text(ini, encoding="utf-8")
        for fn, size in (files or {}).items():
            (d / fn).write_bytes(b"\x00" * size)
        return d

    def test_override_vertex_count(self) -> None:
        d = self._mod("Big", "[TextureOverrideBigVertexLimitRaise]\nhash = 12345678\noverride_vertex_count = 298161\noverride_byte_stride = 40\n")
        info = gimipatch.mod_vertex_info(d)
        self.assertEqual(info["max"], 298161)
        self.assertEqual(info["override_counts"], [298161])

    def test_position_buffer_fallback(self) -> None:
        ini = ("[ResourceBigPosition]\ntype = Buffer\nstride = 40\nfilename = BigPosition.buf\n\n"
               "[TextureOverrideBigPosition]\nhash = 12345678\nvb0 = ResourceBigPosition\n")
        d = self._mod("Big2", ini, {"BigPosition.buf": 40 * 500})
        info = gimipatch.mod_vertex_info(d)
        self.assertEqual(info["max"], 500)
        self.assertEqual(info["buffer_counts"], [500])

    def test_no_vertex_info(self) -> None:
        d = self._mod("Small", "[TextureOverrideSmall]\nhash = 12345678\ndraw = 100,0\n")
        self.assertEqual(gimipatch.mod_vertex_info(d)["max"], 0)

    def test_disabled_ini_ignored(self) -> None:
        d = self.mods / "Dis"
        d.mkdir()
        (d / "DISABLEDMod.ini").write_text("[TextureOverrideX]\noverride_vertex_count = 300000\n", encoding="utf-8")
        self.assertEqual(gimipatch.mod_vertex_info(d)["max"], 0)

    def test_oversized_mods(self) -> None:
        self._mod("BigOne", "[TextureOverrideB]\noverride_vertex_count = 298161\noverride_byte_stride = 40\n")
        self._mod("Normal", "[TextureOverrideN]\noverride_vertex_count = 5000\noverride_byte_stride = 40\n")
        out = gimipatch.oversized_mods(self.mods)
        self.assertEqual([d["name"] for d in out], ["BigOne"])
        self.assertEqual(out[0]["max_vertices"], 298161)
        self.assertEqual(out[0]["over"], 298161 - 220_000)


class TestPlanModGimiLimit(unittest.TestCase):
    def setUp(self) -> None:
        self.base = _make_dir("plan")
        self.gd = self.base / "GIMI"
        self.gd.mkdir()
        (self.gd / "d3d11.dll").write_bytes(_fake_dll(gimipatch.GIMI_LEGACY_LIMIT_BYTES))
        self._old_gimi_dir = config.GIMI_DIR
        config.GIMI_DIR = self.gd
        self.mods = self.base / "Mods"
        self.mods.mkdir()

    def tearDown(self) -> None:
        config.GIMI_DIR = self._old_gimi_dir
        shutil.rmtree(self.base, ignore_errors=True)

    def _mod(self, name: str, vcount: int) -> Path:
        d = self.mods / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "Mod.ini").write_text(
            f"[TextureOverride{name}VertexLimitRaise]\nhash = 12345678\noverride_vertex_count = {vcount}\noverride_byte_stride = 40\n",
            encoding="utf-8")
        return d

    def _rules(self, mod: Path) -> list[str]:
        return [a.get("rule") for a in pipeline.plan_mod(mod, modules=["structure"])]

    def test_plan_warns_oversized_with_legacy_loader(self) -> None:
        d = self._mod("Big", 298161)
        rules = self._rules(d)
        self.assertIn("GIMI-VTX-LIMIT", rules)

    def test_plan_no_warning_when_raised(self) -> None:
        d = self._mod("Big", 298161)
        gimipatch.patch_loader(self.gd)
        self.assertNotIn("GIMI-VTX-LIMIT", self._rules(d))

    def test_plan_no_warning_for_small_mod(self) -> None:
        d = self._mod("Small", 5000)
        self.assertNotIn("GIMI-VTX-LIMIT", self._rules(d))

    def test_repair_patches_loader_once(self) -> None:
        d = self._mod("Big", 298161)
        old_backup, old_report, old_work = config.BACKUP_ROOT, config.REPORT_DIR, config.WORK_DIR
        config.BACKUP_ROOT = self.base / "backups"
        config.REPORT_DIR = self.base / "reports"
        config.WORK_DIR = self.base / "work"
        try:
            res = pipeline.repair_mod(d, backup_root=config.BACKUP_ROOT, modules=["structure"],
                                      write_report_file=False)
            applied = [a.get("rule") for a in res.get("applied", [])]
            self.assertIn("GIMI-VTX-PATCH", applied)
            self.assertEqual(gimipatch.loader_status(self.gd)["state"], "raised")
            self.assertTrue((self.gd / gimipatch.BACKUP_NAME).is_file())
            # 第二次修复：已扩容，不再出现 PATCH 动作（幂等）
            res2 = pipeline.repair_mod(d, backup_root=config.BACKUP_ROOT, modules=["structure"],
                                       write_report_file=False)
            applied2 = [a.get("rule") for a in res2.get("applied", [])]
            self.assertNotIn("GIMI-VTX-PATCH", applied2)
        finally:
            config.BACKUP_ROOT, config.REPORT_DIR, config.WORK_DIR = old_backup, old_report, old_work


if __name__ == "__main__":
    unittest.main(verbosity=2)
