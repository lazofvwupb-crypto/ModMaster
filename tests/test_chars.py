"""角色识别 / 查重误判修复 自测（v1.1.10）。

覆盖：
- 隐藏标记文件（如分享站写入的 .nahidamd）不参与角色识别，不再把无关 Mod 误判成同一角色；
- 只有 1 处弱提及 → 不指定角色（low），避免误判 / 误分组；
- 同角色分组只在双方都是高置信度时成立；同模型（hash 重合）查重不受影响；
- 6.x–7.x 新角色（杜林 / 奥黛塔 / 薇斯纳 / 菲林斯 / 爱诺 / 赫丽娅 / 莉奈娅）与 yaeHair 能正确识别。

运行：
    & 'D:\\GenshinPS\\tools\\venv\\Scripts\\python.exe' 'D:\\GenshinPS\\ModMaster\\tests\\test_chars.py'
所有写入都在 work/test_chars_* 临时目录，不影响真实 GIMI\\Mods。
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

from modmaster import chars, config  # noqa: E402

_WORK_ROOT = config.WORK_DIR
_NAHIDAMD = b"aksm-Q2hhbGxlbmdlTGljZW5zZQ==\n"


def _make_env(name: str) -> Path:
    base = _WORK_ROOT / f"test_chars_{name}_{int(time.time() * 1000) % 100000}"
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _mkmod(root: Path, name: str, ini_text: str = "[TextureOverrideA]\nhash = aaaaaaaa\n",
           extra: dict | None = None) -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "merged.ini").write_text(ini_text, encoding="utf-8")
    for rel, content in (extra or {}).items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return d


class TestCharacterIdentify(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("ident")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_hidden_marker_ignored_in_evidence(self):
        # 无关 Mod 里带分享站的隐藏标记 .nahidamd —— 不能因此被认成纳西妲
        d = _mkmod(self.base, "ModX", extra={".nahidamd": _NAHIDAMD})
        ev = chars._evidence(d)
        self.assertNotIn("nahidamd", ev.lower())
        ch = chars.identify(["ModX"], d)
        self.assertIsNone(ch["char_id"], ch)
        self.assertEqual(ch["name"], "未识别角色")

    def test_single_weak_mention_not_identified(self):
        # 文本里只出现 1 次角色名：证据不足，不指定角色
        d = _mkmod(self.base, "ModY", "[TextureOverrideA]\nhash = aaaaaaaa\n; Nahida edit\n")
        ch = chars.identify(["ModY"], d)
        self.assertIsNone(ch["char_id"], ch)
        self.assertEqual(ch["confidence"], "low")
        self.assertTrue(any("弱证据" in r for r in ch["reasons"]), ch["reasons"])

    def test_content_hits_identify_character(self):
        # 多处出现（INI 节名/资源名）→ 高置信度识别
        ini = "[TextureOverrideNahidaBody]\nhash = aaaaaaaa\n" \
              "[TextureOverrideNahidaHead]\nhash = bbbbbbbb\n" \
              "[ResourceNahidaBodyPosition]\nfilename = NahidaBodyPosition.buf\n"
        d = _mkmod(self.base, "ModZ", ini)
        ch = chars.identify(["ModZ"], d)
        self.assertEqual(ch["char_id"], "nahida", ch)
        self.assertEqual(ch["confidence"], "high")

    def test_folder_identifies_new_characters(self):
        cases = [
            ("두린 Lv999", "durin"),
            ("두린시리링", "durin"),
            ("DurinWing", "durin"),
            ("Odette Lolita Mod", "odette"),
            ("VesnaNudeModRenKamui", "vesna"),
            ("Noy over Flins", "flins"),
            ("Aino Suuna", "aino"),
            ("HeliaSummer SimpleMod", "helia"),
            ("Linnea Hyacine Mod", "linnea"),
            ("yaeHair", "yae"),
            ("杜林", "durin"),
            ("奥黛塔", "odette"),
            ("薇斯纳", "vesna"),
        ]
        for name, expect in cases:
            with self.subTest(name=name):
                ch = chars.identify([name])
                self.assertEqual(ch["char_id"], expect, ch)
                self.assertEqual(ch["confidence"], "high", ch)

    def test_old_characters_still_identified(self):
        # 文件夹名命中的老角色
        for name, expect in [("NahidaOld", "nahida"), ("KeqingRadiantMelody", "keqing"),
                             ("BimboKokomi", "kokomi"), ("KeqingOld", "keqing")]:
            with self.subTest(name=name):
                d = _mkmod(self.base, name, "[TextureOverrideX]\nhash = aaaaaaaa\n")
                ch = chars.identify([name], d)
                self.assertEqual(ch["char_id"], expect, ch)
        # 文件夹名不带角色名（果绳 / CocoaLoaf）：靠内容证据识别
        for name, expect, cname in [("果绳", "keqing", "Keqing"), ("CocoaLoaf", "nahida", "Nahida")]:
            with self.subTest(name=name):
                d = _mkmod(self.base, name,
                           f"[TextureOverride{cname}Body]\nhash = aaaaaaaa\n"
                           f"[TextureOverride{cname}Head]\nhash = bbbbbbbb\n"
                           f"[Resource{cname}BodyPosition]\nfilename = {cname}BodyPosition.buf\n")
                ch = chars.identify([name], d)
                self.assertEqual(ch["char_id"], expect, ch)
                self.assertEqual(ch["confidence"], "high", ch)


class TestDuplicateScan(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("dup")
        self.mods = self.base / "Mods"
        self.mods.mkdir(parents=True, exist_ok=True)
        self._old_mods = config.MODS_DIR
        config.MODS_DIR = self.mods

    def tearDown(self):
        config.MODS_DIR = self._old_mods
        shutil.rmtree(self.base, ignore_errors=True)

    def test_hidden_marker_no_false_group(self):
        # 多个无关 Mod 都带 .nahidamd：不再被当成纳西妲并互相查重
        for nm, h in [("Aino Suuna", "11111111"), ("HeliaSummer SimpleMod", "22222222"),
                      ("두린 Lv999", "33333333"), ("SomeOtherMod", "44444444")]:
            _mkmod(self.mods, nm, f"[TextureOverrideA]\nhash = {h}\n", extra={".nahidamd": _NAHIDAMD})
        info = chars.scan_duplicates(self.mods)
        self.assertEqual(info["groups"], [], info["groups"])
        by_name = {a["name"]: a for a in info["assignments"]}
        self.assertEqual(by_name["Aino Suuna"]["char_id"], "aino")
        self.assertEqual(by_name["두린 Lv999"]["char_id"], "durin")
        self.assertEqual(by_name["SomeOtherMod"]["char_id"], None)

    def test_true_same_character_grouped(self):
        _mkmod(self.mods, "NahidaOld", "[TextureOverrideA]\nhash = aaaaaaaa\n")
        _mkmod(self.mods, "NahidaNew", "[TextureOverrideA]\nhash = bbbbbbbb\n")
        info = chars.scan_duplicates(self.mods)
        groups = info["groups"]
        self.assertEqual(len(groups), 1, groups)
        g = groups[0]
        self.assertEqual(g["reason_kind"], "character")
        self.assertTrue(g["conflict"])
        self.assertEqual({m["name"] for m in g["members"]}, {"NahidaOld", "NahidaNew"})

    def test_weak_mentions_not_grouped(self):
        # 两个无关 Mod 的文本里各只出现 1 次 Nahida：不识别、不成组
        _mkmod(self.mods, "ModA", "[TextureOverrideA]\nhash = aaaaaaaa\n; Nahida mention\n")
        _mkmod(self.mods, "ModB", "[TextureOverrideA]\nhash = bbbbbbbb\n; Nahida mention\n")
        info = chars.scan_duplicates(self.mods)
        self.assertEqual(info["groups"], [], info["groups"])
        self.assertTrue(all(a["char_id"] is None for a in info["assignments"]), info["assignments"])

    def test_hash_overlap_still_detected(self):
        # 不同角色名但模型 hash 重合 → 仍按同模型查重
        _mkmod(self.mods, "SomeModA", "[TextureOverrideX]\nhash = aaaaaaaa\n[TextureOverrideY]\nhash = bbbbbbbb\n")
        _mkmod(self.mods, "SomeModB", "[TextureOverrideX]\nhash = aaaaaaaa\n[TextureOverrideY]\nhash = bbbbbbbb\n")
        info = chars.scan_duplicates(self.mods)
        self.assertEqual(len(info["groups"]), 1, info["groups"])
        self.assertEqual(info["groups"][0]["reason_kind"], "model")


class TestImportDuplicates(unittest.TestCase):
    def setUp(self):
        self.base = _make_env("import")
        self.mods = self.base / "Mods"
        self.mods.mkdir(parents=True, exist_ok=True)
        self._old_mods = config.MODS_DIR
        config.MODS_DIR = self.mods

    def tearDown(self):
        config.MODS_DIR = self._old_mods
        shutil.rmtree(self.base, ignore_errors=True)

    def test_import_hidden_marker_not_duplicate(self):
        # 已装 Aino 与待导入的无关 Mod 都带 .nahidamd：不能因此拦成「同角色」
        _mkmod(self.mods, "Aino Suuna", "[TextureOverrideA]\nhash = aaaaaaaa\n", extra={".nahidamd": _NAHIDAMD})
        staging = _mkmod(self.base, "SomeOtherMod", "[TextureOverrideB]\nhash = bbbbbbbb\n",
                         extra={".nahidamd": _NAHIDAMD})
        info = chars.find_import_duplicates(staging, ["SomeOtherMod"])
        self.assertFalse(info["duplicate"], info["matches"])
        self.assertEqual(info["matches"], [])

    def test_import_same_character_still_caught(self):
        _mkmod(self.mods, "NahidaOld", "[TextureOverrideA]\nhash = aaaaaaaa\n")
        staging = _mkmod(self.base, "NahidaNew", "[TextureOverrideB]\nhash = bbbbbbbb\n")
        info = chars.find_import_duplicates(staging, ["NahidaNew"])
        self.assertTrue(info["duplicate"], info["matches"])
        names = {m["name"] for m in info["matches"]}
        self.assertIn("NahidaOld", names)
        self.assertTrue(any("同角色" in r for m in info["matches"] for r in m["reasons"]))


class TestHashAndOverride(unittest.TestCase):
    """v1.1.11：模型哈希指纹 + 手动标记 + 词典补全。"""

    def setUp(self):
        self.base = _make_env("hash")
        self.mods = self.base / "Mods"
        self.mods.mkdir(parents=True, exist_ok=True)
        self._old_mods = config.MODS_DIR
        config.MODS_DIR = self.mods

    def tearDown(self):
        config.MODS_DIR = self._old_mods
        shutil.rmtree(self.base, ignore_errors=True)

    def test_hash_index_and_chain(self):
        idx = chars.hash_character_index()
        self.assertIn("ningguang", idx.get("f9e1b52b", set()))
        self.assertIn("odette", idx.get("6e92bf69", set()))
        # 旧哈希经 GIFix 映射链推到 7.2
        self.assertEqual(chars._chain_hash("e4fc5902"), "4c2f9a0a")
        self.assertEqual(chars._chain_hash("55b43e99"), "f9e1b52b")

    def test_hash_identifies_character_high(self):
        d = _mkmod(self.base, "ModHashNing", "[TextureOverrideNingguangVertexLimitRaise]\nhash = 4c2f9a0a\n")
        ch = chars.identify(["ModHashNing"], d)
        self.assertEqual(ch["char_id"], "ningguang", ch)
        self.assertEqual(ch["confidence"], "high", ch)
        self.assertTrue(any("哈希" in r for r in ch["reasons"]), ch["reasons"])

    def test_old_hash_chain_identifies_character(self):
        # 4.1 时代老哈希（e4fc5902 → 6d197625 → 4c2f9a0a 宁光）
        d = _mkmod(self.base, "ModOldNing", "[TextureOverrideNingguangVertexLimitRaise]\nhash = e4fc5902\n")
        ch = chars.identify(["ModOldNing"], d)
        self.assertEqual(ch["char_id"], "ningguang", ch)
        self.assertEqual(ch["confidence"], "high", ch)

    def test_new_char_hash_identifies_odette(self):
        d = _mkmod(self.base, "ModX", "[TextureOverrideOdetteBodyVertexLimitRaise]\nhash = 919d78ee\n")
        ch = chars.identify(["ModX"], d)
        self.assertEqual(ch["char_id"], "odette", ch)
        self.assertEqual(ch["confidence"], "high", ch)

    def test_unknown_hash_not_identified(self):
        d = _mkmod(self.base, "ModZ", "[TextureOverrideA]\nhash = deadbeef\n")
        ch = chars.identify(["ModZ"], d)
        self.assertIsNone(ch["char_id"], ch)
        self.assertIn(ch["confidence"], ("low", "none"), ch)

    def test_manual_override_wins_and_clears(self):
        d = _mkmod(self.base, "ModNoName", "[TextureOverrideA]\nhash = deadbeef\n")
        ch = chars.identify(["ModNoName"], d)
        self.assertIsNone(ch["char_id"], ch)
        chars.set_character_override(d, "odette")
        self.assertEqual(chars.get_character_override(d), "odette")
        ch = chars.identify(["ModNoName"], d)
        self.assertEqual(ch["char_id"], "odette", ch)
        self.assertEqual(ch["confidence"], "high", ch)
        self.assertTrue(any("手动标记" in r for r in ch["reasons"]), ch["reasons"])
        # 清除后恢复自动识别
        chars.set_character_override(d, None)
        self.assertIsNone(chars.get_character_override(d))
        ch = chars.identify(["ModNoName"], d)
        self.assertIsNone(ch["char_id"], ch)

    def test_override_overrides_hash_identification(self):
        # 手动标记优先于哈希：本应识别为 odette 的 Mod 标成 ningguang
        d = _mkmod(self.base, "ModM", "[TextureOverrideOdetteBodyVertexLimitRaise]\nhash = 919d78ee\n")
        self.assertEqual(chars.identify(["ModM"], d)["char_id"], "odette")
        chars.set_character_override(d, "ningguang")
        ch = chars.identify(["ModM"], d)
        self.assertEqual(ch["char_id"], "ningguang", ch)

    def test_override_preserves_other_state(self):
        import json

        d = _mkmod(self.base, "ModS", "[TextureOverrideA]\nhash = deadbeef\n")
        sp = d / chars.STATE_FILE
        sp.write_text('{"remaps": {"a.buf": ["Ningguang Base"]}, "extra": 1}', encoding="utf-8")
        chars.set_character_override(d, "jean")
        st = json.loads(sp.read_text(encoding="utf-8"))
        self.assertEqual(st.get("char_override"), "jean")
        self.assertEqual(st.get("remaps"), {"a.buf": ["Ningguang Base"]})
        self.assertEqual(st.get("extra"), 1)
        chars.set_character_override(d, None)
        st = json.loads(sp.read_text(encoding="utf-8"))
        self.assertNotIn("char_override", st)
        self.assertEqual(st.get("remaps"), {"a.buf": ["Ningguang Base"]})

    def test_override_used_in_scan_duplicates(self):
        # 哈希识别出同角色 + 另一份无证据 Mod 手动标记为同角色 → 成组
        _mkmod(self.mods, "ModHashNing", "[TextureOverrideNingguangVertexLimitRaise]\nhash = 4c2f9a0a\n")
        _mkmod(self.mods, "ModTwo", "[TextureOverrideB]\nhash = bbbbbbbb\n")
        info = chars.scan_duplicates(self.mods)
        self.assertEqual([g for g in info["groups"] if g["reason_kind"] == "character"], [])
        chars.set_character_override(self.mods / "ModTwo", "ningguang")
        info = chars.scan_duplicates(self.mods)
        groups = [g for g in info["groups"] if g["reason_kind"] == "character"]
        self.assertEqual(len(groups), 1, info["groups"])
        self.assertEqual({m["name"] for m in groups[0]["members"]}, {"ModHashNing", "ModTwo"})

    def test_new_classic_and_new_chars_in_dictionary(self):
        cases = [("Eula", "eula"), ("Kazuha", "kazuha"), ("Diona", "diona"), ("Rosaria", "rosaria"),
                 ("Xinyan", "xinyan"), ("Yanfei", "yanfei"), ("Yaoyao", "yaoyao"), ("Mika", "mika"),
                 ("Aloy", "aloy"), ("Sethos", "sethos"), ("Ineffa", "ineffa"), ("Lauma", "lauma"),
                 ("Nefer", "nefer"), ("Varka", "varka"), ("Nicole", "nicole"), ("Alice", "alice"),
                 ("瓦蕾莎", "varesa")]
        for folder, cid in cases:
            d = _mkmod(self.base, folder, "[TextureOverrideA]\nhash = deadbeef\n")
            ch = chars.identify([folder], d)
            self.assertEqual(ch["char_id"], cid, f"{folder}: {ch}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
