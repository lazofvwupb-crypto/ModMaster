"""游戏内切换按键说明（keybinds 解析）自测。

运行：
    & 'D:\\GenshinPS\\tools\\venv\\Scripts\\python.exe' 'D:\\GenshinPS\\ModMaster\\tests\\test_keybinds.py'
只读取真实 Mods 做只读抽查，不写入、不改动任何文件。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modmaster import keybinds  # noqa: E402


class TestFormatAndParts(unittest.TestCase):
    def test_format_key(self):
        self.assertEqual(keybinds.format_key("VK_RIGHT"), "→")
        self.assertEqual(keybinds.format_key("VK_LEFT"), "←")
        self.assertEqual(keybinds.format_key("VK_UP"), "↑")
        self.assertEqual(keybinds.format_key("VK_DOWN"), "↓")
        self.assertEqual(keybinds.format_key("VK_SPACE"), "空格")
        self.assertEqual(keybinds.format_key("q"), "Q")
        self.assertEqual(keybinds.format_key("5"), "5")
        self.assertEqual(keybinds.format_key("control VK_R"), "Ctrl + R")
        self.assertEqual(keybinds.format_key(""), "")

    def test_merged_parts(self):
        txt = "; Merged Mod: .\\1 - Tartaglia\\Childe.ini, .\\2 - TartagliaDelusion\\Childe.ini, .\\3 - X\\Childe.ini"
        self.assertEqual(keybinds.merged_parts(txt), ["Tartaglia", "TartagliaDelusion", "X"])
        txt2 = "; Merged Mod: .\\Default\\Klee.ini, .\\NoBackpack\\Klee.ini, .\\NoBackpackNohat\\Klee.ini"
        self.assertEqual(keybinds.merged_parts(txt2), ["Default", "NoBackpack", "NoBackpackNohat"])
        txt3 = "; Merged Mod: .\\0. maribarbaranun\\Barbara.ini, .\\1. maribarbaradress\\Barbara.ini"
        self.assertEqual(keybinds.merged_parts(txt3), ["maribarbaranun", "maribarbaradress"])
        self.assertEqual(keybinds.merged_parts("[Constants]\nfoo=1\n"), [])


class TestParse(unittest.TestCase):
    def test_manual_swap_and_shader(self):
        txt = (
            "; Merged Mod: .\\1 - Tartaglia\\Childe.ini, .\\2 - TartagliaDelusion\\Childe.ini, "
            ".\\3 - TartagliaDelusionMaskless\\Childe.ini, .\\4 - TartagliaHarbinger\\Childe.ini\n"
            "[Constants]\n"
            "global persist $swapvar = 0\n"
            "global persist $mask = 0\n"
            "global $foulLegacy = 0\n"
            "global $active = 0\n"
            "global $alwaysOnShader = 0\n"
            "[KeySwap]\n"
            "condition = $active == 1\n"
            "key = VK_RIGHT\n"
            "back = VK_LEFT\n"
            "type = cycle\n"
            "$swapvar = 0,1,2,3\n"
            "[KeyShader]\n"
            "key = 5\n"
            "type = cycle\n"
            "$alwaysOnShader = 0,1\n"
        )
        es = keybinds.parse_ini(txt, "merged.ini")
        self.assertEqual(len(es), 2)
        e = es[0]
        self.assertEqual(e["key_text"], "→ / ←")
        self.assertEqual(e["desc"], "切换形态")
        self.assertEqual(e["text"],
                         "切换形态：Tartaglia → TartagliaDelusion → TartagliaDelusionMaskless → TartagliaHarbinger")
        self.assertEqual(e["labels"], ["Tartaglia", "TartagliaDelusion", "TartagliaDelusionMaskless", "TartagliaHarbinger"])
        self.assertEqual(e["values"], ["0", "1", "2", "3"])
        self.assertEqual(e["condition_text"], "")
        self.assertEqual(e["type_text"], "循环切换")
        self.assertEqual(es[1]["key_text"], "5")
        self.assertEqual(es[1]["text"], "切换 Shader 常亮：关 → 开")
        self.assertEqual(es[1]["labels"], ["关", "开"])
        self.assertEqual(es[1]["kind"], "toggle")

    def test_auto_version_keys(self):
        txt = (
            "[KeySwap]\n"
            "condition = $active == 1\n"
            "key = 5\n"
            "type = cycle\n"
            "$alwaysOnShader = 0,1\n"
            "[KeyDelusionMask]\n"
            "condition = $active == 1\n"
            "key = 6\n"
            "type = cycle\n"
            "$mask = 0,1\n"
            "[KeyBurst]\n"
            "key = q\n"
            "type = cycle\n"
            "$burst = 1\n"
        )
        es = keybinds.parse_ini(txt, "merged.ini")
        self.assertEqual([e["key_text"] for e in es], ["5", "6", "Q"])
        self.assertEqual(es[0]["text"], "切换 Shader 常亮：关 → 开")
        self.assertEqual(es[1]["text"], "切换面具：关 → 开")
        self.assertEqual(es[2]["text"], "触发爆发 / 技能特效")
        self.assertEqual(es[2]["kind"], "trigger")

    def test_klee_texvar(self):
        txt = (
            "; Merged Mod: .\\Default\\Klee.ini, .\\NoBackpack\\Klee.ini, .\\NoBackpackNohat\\Klee.ini\n"
            "[KeySwap]\n"
            "key = VK_RIGHT\n"
            "back = VK_LEFT\n"
            "type = cycle\n"
            "$swapvar = 0,1,2\n"
            "[KeyTex]\n"
            "key = VK_DOWN\n"
            "back = VK_UP\n"
            "type = cycle\n"
            "$texvar = 0,1,2,3,4,5\n"
        )
        es = keybinds.parse_ini(txt, "merged.ini")
        self.assertEqual(es[0]["text"], "切换形态：Default → NoBackpack → NoBackpackNohat")
        self.assertEqual(es[1]["key_text"], "↓ / ↑")
        self.assertEqual(es[1]["text"], "切换贴图样式：共 6 档（0–5，按键轮流切换）")
        self.assertIsNone(es[1]["labels"])

    def test_condition_text(self):
        txt = (
            "[KeyUnderwaterOutfitSelect]\n"
            "condition = $active == 1 && $submerged == 1\n"
            "key = ]\n"
            "type = cycle\n"
            "$underwaterOutfitSelect = 0,1\n"
            "[KeySwap_Alt]\n"
            "condition = $active == 1 && $submerged == 0 && $underwaterOutfit == 0\n"
            "key = ]\n"
            "type = cycle\n"
            "$swapvar = 0,2\n"
            "[KeySwap]\n"
            "condition = $active == 1 && $submerged == 0 && $underwaterOutfit == 1\n"
            "key = ]\n"
            "type = cycle\n"
            "$swapvar = 0,1,2,3\n"
        )
        es = keybinds.parse_ini(txt, "merged.ini")
        self.assertEqual(es[0]["condition_text"], "该角色出战时 且 潜水时")
        self.assertEqual(es[1]["condition_text"], "该角色出战时 且 未潜水时 且 陆地服装")
        self.assertEqual(es[2]["condition_text"], "该角色出战时 且 未潜水时 且 潜水服装")
        self.assertEqual(es[0]["values"], ["0", "1"])

    def test_trigger_with_side_vars_and_condition(self):
        txt = (
            "[KeyQ]\n"
            "condition = $active == 1 && time - $burst_start_time > $burst_cooldown\n"
            "key = q\n"
            "type = cycle\n"
            "$is_burst = 1\n"
            "$press = 1\n"
        )
        es = keybinds.parse_ini(txt, "merged.ini", )
        self.assertEqual(len(es), 1)
        e = es[0]
        self.assertEqual(e["var"], "$is_burst")
        self.assertEqual(e["text"], "触发爆发 / 技能特效")
        self.assertEqual(e["condition_text"], "该角色出战时 且 爆发冷却结束后")
        self.assertEqual(e["values"], ["1"])
        self.assertNotIn("press", e["text"])

    def test_toggle_named_vars(self):
        txt = (
            "[Keypanty]\n"
            "key = VK_DOWN\n"
            "type = cycle\n"
            "$swappanty = 0,1\n"
            "[Keypatch]\n"
            "key = VK_UP\n"
            "type = cycle\n"
            "$swappatch = 0,1\n"
        )
        es = keybinds.parse_ini(txt, "merged.ini")
        self.assertEqual(es[0]["text"], "切换内衣款式：关 → 开")
        self.assertEqual(es[1]["text"], "切换补丁细节：关 → 开")

    def test_no_keys(self):
        txt = "[Constants]\n$swapvar = 0\n[TextureOverrideX]\nhash = 12345678\n"
        self.assertEqual(keybinds.parse_ini(txt, "x.ini"), [])
        self.assertEqual(keybinds.summary([]), "")


class TestRealMods(unittest.TestCase):
    """只读抽查本机真实 Mods（不存在则跳过）。"""

    def setUp(self):
        # 真实 Mods 的固定路径优先（全量测试里其它用例会把 config.MODS_DIR 指向临时目录）
        real = Path(r"D:\GenshinPS\GIMI\Mods")
        if real.is_dir() and (real / "ImmersiveTartaglia").is_dir():
            self.mods = real
            return
        try:
            from modmaster import config
            self.mods = Path(config.MODS_DIR)
        except Exception:
            self.mods = real

    def _mod(self, name: str) -> Path | None:
        p = self.mods / name
        return p if p.is_dir() else None

    def test_childe_merged_pack(self):
        p = self._mod("ImmersiveTartaglia")
        if not p:
            self.skipTest("未找到 ImmersiveTartaglia")
        vs = sorted(x.name for x in p.iterdir() if x.is_dir())
        self.assertIn("v4 - manual", vs)
        m = keybinds.variant_summary(p / "v4 - manual")
        self.assertIn("→ / ← 切换形态", m)
        self.assertIn("5 切换 Shader 常亮", m)
        # 当前启用的版本应能扫描到按键，且详细文本里带形态名
        es = keybinds.scan_mod(p)
        self.assertGreaterEqual(len(es), 2)
        swap = next((e for e in es if e["key_text"] == "→ / ←"), None)
        self.assertIsNotNone(swap)
        self.assertIn("Tartaglia", swap["text"])
        self.assertIn("TartagliaHarbinger", swap["text"])

    def test_klee_keys(self):
        p = self._mod("可莉")
        if not p:
            self.skipTest("未找到 可莉")
        es = keybinds.scan_mod(p)
        txt = keybinds.summary(es)
        self.assertIn("→ / ← 切换形态", txt)
        self.assertIn("↓ / ↑ 切换贴图样式", txt)
        tex = next((e for e in es if e["key_text"] == "↓ / ↑"), None)
        self.assertIsNotNone(tex)
        self.assertIn("共 6 档", tex["text"])

    def test_fnn_conditions(self):
        p = self._mod("fnn")
        if not p:
            self.skipTest("未找到 fnn")
        es = keybinds.scan_mod(p)
        conds = {e["section"]: e["condition_text"] for e in es}
        self.assertEqual(conds.get("KeyUnderwaterOutfitSelect"), "该角色出战时 且 潜水时")
        self.assertIn("陆地服装", conds.get("KeySwap_Alt", ""))

    def test_mods_without_keys(self):
        p = self._mod("Ayaka")
        if not p:
            self.skipTest("未找到 Ayaka")
        self.assertEqual(keybinds.scan_mod(p), [])
        self.assertEqual(keybinds.variant_summary(p), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
