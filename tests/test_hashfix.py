"""hashfix.py 模块测试：4.1 顶点组重映射（多版本/合并包子目录里的 blend .buf）。"""
import json
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modmaster import hashfix

# 4.1 旧哈希（宁光 VertexLimitRaise 4.1 时代）
OLD_41 = "e4fc5902"
# 4.4-4.7 时代 remap 键（宁光 draw_vb）
KEY_44 = "6d197625"
# 7.2 新哈希（宁光 draw_vb 7.2）
NEW_72 = "4c2f9a0a"
# 7.2 原生哈希（Barbara draw_vb 7.2，绝不能触发重映射）
BARBARA_72 = "22a31278"
BARBARA_REMAP_KEY = "02089582"


def _blend_buf(records):
    """构造 GIFix 32 字节 stride blend 缓冲：4 个 float 权重 + 4 个 uint32 顶点组索引。"""
    out = bytearray()
    for weights, indices in records:
        out += struct.pack("<4f", *weights)
        out += struct.pack("<4I", *indices)
    return bytes(out)


def _rec(weight, index):
    """单权重顶点：所有权重都放在第 0 组（旧编号 index）。"""
    return ([weight, 0.0, 0.0, 0.0], [index, 0, 0, 0])


class HashfixBase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="mm_hashfix_"))
        self.mod_root = self.temp_dir / "mod"
        self.mod_root.mkdir()
        self.backup_dir = self.temp_dir / "backup"
        self.backup_dir.mkdir()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def write(self, rel: str, text: str) -> Path:
        p = self.mod_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def write_blend(self, rel: str, records) -> Path:
        p = self.mod_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_blend_buf(records))
        return p


class TestRemapTriggers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = hashfix.load_maps()
        cls.maps = cls.data["maps"]
        cls.remaps = cls.data["remaps"]

    def test_41_old_hash_triggers_its_44_remap_key(self):
        info = self.remaps[KEY_44]
        self.assertEqual(info["name"], "Ningguang Base")
        self.assertIn(KEY_44, info["triggers"])
        self.assertIn(OLD_41, info["triggers"])

    def test_72_target_hashes_are_never_triggers(self):
        """7.2 时代原生 Mod 只有 7.2 新哈希 —— 不能触发重映射（否则会二次映射损坏顶点组）。"""
        triggers = set()
        for info in self.remaps.values():
            triggers |= set(info.get("triggers") or {})
        new72 = set(self.maps["7.2"].values())
        self.assertEqual(triggers & new72, set())

    def test_remap_hits_accepts_41_old_and_44_key_only(self):
        self.assertEqual(hashfix._remap_hits(f"hash = {OLD_41}", self.remaps), [KEY_44])
        self.assertEqual(hashfix._remap_hits(f"hash = {KEY_44}", self.remaps), [KEY_44])
        # 7.2 新哈希 / 原生 7.2 哈希都不触发
        self.assertEqual(hashfix._remap_hits(f"hash = {NEW_72}", self.remaps), [])
        self.assertEqual(hashfix._remap_hits(f"hash = {BARBARA_72}", self.remaps), [])
        # 4.4 时代的 remap 键本身（如 Barbara 的 02089582）按 GIFix 规则仍算触发
        self.assertEqual(hashfix._remap_hits(f"hash = {BARBARA_REMAP_KEY}", self.remaps), [BARBARA_REMAP_KEY])

    def test_remap_hit_tokens_reports_matched_hash(self):
        self.assertEqual(hashfix._remap_hit_tokens(f"x = {OLD_41}", self.remaps), {KEY_44: [OLD_41]})
        self.assertEqual(hashfix._remap_hit_tokens(f"x = {KEY_44}", self.remaps), {KEY_44: [KEY_44]})


class TestModBlends(HashfixBase):
    def test_recursive_and_filters(self):
        self.write("merged.ini", "hash = " + KEY_44)
        self.write_blend("no skirt/NingguangBlend.buf", [_rec(1.0, 3)])
        self.write_blend("skirt/NingguangBlend.buf", [_rec(1.0, 4)])
        self.write_blend("no skirt/NingguangPosition.buf", [_rec(1.0, 3)])  # 不含 blend
        self.write_blend("no skirt/NingguangBlend.buf.bak", [_rec(1.0, 3)])  # 备份
        self.write_blend("top/NingguangBlend.buf", [_rec(1.0, 3)])
        got = [Path(p).relative_to(self.mod_root).as_posix() for p in hashfix._mod_blends(self.mod_root)]
        self.assertEqual(got, ["no skirt/NingguangBlend.buf", "skirt/NingguangBlend.buf", "top/NingguangBlend.buf"])

    def test_missing_blend_returns_empty(self):
        self.write("merged.ini", "hash = " + KEY_44)
        self.assertEqual(hashfix._mod_blends(self.mod_root), [])


class TestRemapPlanApply(HashfixBase):
    def _merged(self, hash_line: str) -> str:
        return (
            "; Merged Mod: .\\no skirt\\Ningguang.ini, .\\skirt\\Ningguang.ini\n"
            "[TextureOverrideNingguangVertexLimitRaise]\n"
            f"{hash_line}\n"
        )

    def _write_41_mod(self, hash_line: str = OLD_41, blends=(("no skirt/NingguangBlend.buf", 2), ("skirt/NingguangBlend.buf", 4))):
        # 4.1 老 Mod 布局：merged.ini 在包根，blend 在版本子目录里
        self.write("merged.ini", self._merged(f"hash = {hash_line}"))
        for rel, old_idx in blends:
            self.write_blend(rel, [_rec(1.0, old_idx)])
        self.write("no skirt/DISABLEDNingguang.ini", f"hash = {hash_line}")

    def test_41_old_mod_subdir_blends_planned_and_remapped(self):
        self._write_41_mod()
        acts = hashfix.plan(self.mod_root)
        remap = [a for a in acts if a.rule == "HASH-4.1-REMAP"]
        self.assertEqual(len(remap), 1, [(a.rule, a.title) for a in acts])
        self.assertEqual(remap[0].severity, "fix")
        self.assertIn("Ningguang Base", remap[0].title)
        self.assertIn("2 个 blend 文件", remap[0].title)
        self.assertIn(OLD_41, remap[0].detail)

        applied = hashfix.apply(self.mod_root, self.backup_dir)
        remap_applied = [a for a in applied if a.rule == "HASH-4.1-REMAP" and a.applied]
        self.assertEqual(len(remap_applied), 1, [(a.rule, a.title) for a in applied])
        self.assertIn("已重映射 4.1 顶点组（Ningguang Base）：2 个 blend 文件", remap_applied[0].title)

        mapping = hashfix.load_maps()["remaps"][KEY_44]["mapping"]
        for rel, old_idx in (("no skirt/NingguangBlend.buf", 2), ("skirt/NingguangBlend.buf", 4)):
            raw = (self.mod_root / rel).read_bytes()
            new_idx = struct.unpack_from("<I", raw, 16)[0]
            self.assertEqual(new_idx, mapping[old_idx], rel)
            # 权重不变
            self.assertEqual(struct.unpack_from("<f", raw, 0)[0], 1.0)
            # 备份是原始内容
            bk = self.backup_dir / rel
            self.assertTrue(bk.is_file(), rel)
            self.assertEqual(struct.unpack_from("<I", bk.read_bytes(), 16)[0], old_idx)
        # 状态文件记录了两份 blend
        state = json.loads((self.mod_root / ".modmaster_state.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(state["remaps"]), ["no skirt/NingguangBlend.buf", "skirt/NingguangBlend.buf"])
        self.assertEqual(state["remaps"]["skirt/NingguangBlend.buf"], ["Ningguang Base"])
        # INI 里的 4.1 旧哈希已被替换为 4.4 键（下一轮修 4.4→7.2）
        ini = (self.mod_root / "merged.ini").read_text(encoding="utf-8")
        self.assertIn(KEY_44, ini)
        self.assertNotIn(OLD_41, ini)

    def test_second_apply_is_idempotent_and_reaches_72(self):
        self._write_41_mod()
        hashfix.apply(self.mod_root, self.backup_dir)
        after_first = {rel: (self.mod_root / rel).read_bytes()
                       for rel in ("no skirt/NingguangBlend.buf", "skirt/NingguangBlend.buf")}
        # 第二轮：4.4 键 → 7.2；blend 已有 state 标记 → 不再改动
        acts2 = hashfix.apply(self.mod_root, self.backup_dir)
        remap2 = [a for a in acts2 if a.rule == "HASH-4.1-REMAP"]
        self.assertEqual(remap2, [])
        for rel, raw in after_first.items():
            self.assertEqual((self.mod_root / rel).read_bytes(), raw, rel)
        self.assertIn(NEW_72, (self.mod_root / "merged.ini").read_text(encoding="utf-8"))
        # 第三轮：无事可做
        acts3 = hashfix.plan(self.mod_root)
        self.assertEqual([a for a in acts3 if a.severity == "fix"], [], [(a.rule, a.title) for a in acts3])

    def test_44_key_mod_with_subdir_blends_remapped(self):
        """已是 4.4 时代（remap 键直接出现）的合并包也要能重映射。"""
        self._write_41_mod(hash_line=KEY_44)
        acts = hashfix.plan(self.mod_root)
        self.assertEqual(len([a for a in acts if a.rule == "HASH-4.1-REMAP"]), 1)
        applied = hashfix.apply(self.mod_root, self.backup_dir)
        self.assertTrue(any(a.rule == "HASH-4.1-REMAP" and a.applied for a in applied))
        mapping = hashfix.load_maps()["remaps"][KEY_44]["mapping"]
        raw = (self.mod_root / "no skirt/NingguangBlend.buf").read_bytes()
        self.assertEqual(struct.unpack_from("<I", raw, 16)[0], mapping[2])
        self.assertIn(NEW_72, (self.mod_root / "merged.ini").read_text(encoding="utf-8"))

    def test_72_native_mod_with_blends_is_not_touched(self):
        """7.2 原生 Mod（只有 7.2 新哈希）不能被重映射。"""
        self._write_41_mod(hash_line=NEW_72)
        before = (self.mod_root / "no skirt/NingguangBlend.buf").read_bytes()
        acts = hashfix.plan(self.mod_root)
        self.assertEqual([a for a in acts if a.rule == "HASH-4.1-REMAP"], [], [(a.rule, a.title) for a in acts])
        applied = hashfix.apply(self.mod_root, self.backup_dir)
        self.assertEqual([a for a in applied if a.rule == "HASH-4.1-REMAP"], [], [(a.rule, a.title) for a in applied])
        self.assertEqual((self.mod_root / "no skirt/NingguangBlend.buf").read_bytes(), before)
        self.assertFalse((self.mod_root / ".modmaster_state.json").exists())

    def test_barbara_72_hash_is_not_touched(self):
        self.write("merged.ini", self._merged(f"hash = {BARBARA_72}"))
        self.write_blend("body/BarbaraBlend.buf", [_rec(1.0, 5)])
        before = (self.mod_root / "body/BarbaraBlend.buf").read_bytes()
        applied = hashfix.apply(self.mod_root, self.backup_dir)
        self.assertEqual([a for a in applied if a.rule == "HASH-4.1-REMAP"], [])
        self.assertEqual((self.mod_root / "body/BarbaraBlend.buf").read_bytes(), before)

    def test_missing_blend_buf_warns(self):
        self.write("merged.ini", self._merged(f"hash = {KEY_44}"))
        acts = hashfix.plan(self.mod_root)
        remap = [a for a in acts if a.rule == "HASH-4.1-REMAP"]
        self.assertEqual(len(remap), 1)
        self.assertEqual(remap[0].severity, "warn")
        self.assertIn("缺少 blend .buf", remap[0].title)
        self.assertIn(KEY_44, remap[0].detail)
        applied = hashfix.apply(self.mod_root, self.backup_dir)
        self.assertTrue(any(a.rule == "HASH-4.1-REMAP" and a.severity == "warn" for a in applied))

    def test_already_remapped_state_skips_blend(self):
        self._write_41_mod()
        hashfix.apply(self.mod_root, self.backup_dir)  # 第一轮：重映射 + state
        # 模拟第二轮时 INI 仍是 4.4 键（未替换成 7.2）→ 触发 remap 但 state 已标记 → 跳过，不再改 blend
        self.write("merged.ini", self._merged(f"hash = {KEY_44}"))
        raw = (self.mod_root / "skirt/NingguangBlend.buf").read_bytes()
        applied = hashfix.apply(self.mod_root, self.backup_dir)
        self.assertEqual([a for a in applied if a.rule == "HASH-4.1-REMAP"], [])
        self.assertEqual((self.mod_root / "skirt/NingguangBlend.buf").read_bytes(), raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
