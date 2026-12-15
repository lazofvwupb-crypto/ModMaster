"""importer.py 模块测试。"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modmaster import importer


class TestImporter(unittest.TestCase):
    def setUp(self):
        """创建临时测试目录。"""
        self.test_dir = Path(tempfile.mkdtemp())
        self.work_dir = self.test_dir / "work"
        self.mods_dir = self.test_dir / "mods"
        self.work_dir.mkdir()
        self.mods_dir.mkdir()
    
    def tearDown(self):
        """清理临时目录。"""
        shutil.rmtree(self.test_dir)
    
    def test_extract_zip(self):
        """测试 zip 解压。"""
        # 创建测试 zip
        test_dir = self.test_dir / "test_extract"
        test_dir.mkdir()
        (test_dir / "file1.txt").write_text("content1")
        (test_dir / "subdir").mkdir()
        (test_dir / "subdir" / "file2.txt").write_text("content2")
        
        # make_archive 会自动追加 .zip，base_name 不能带后缀
        zip_base = self.test_dir / "test"
        zip_file = Path(shutil.make_archive(str(zip_base), 'zip', str(test_dir)))
        
        # 解压
        extracted = importer.extract(zip_file, self.work_dir)
        self.assertTrue(extracted.exists())
        self.assertTrue((extracted / "file1.txt").exists())
        self.assertTrue((extracted / "subdir" / "file2.txt").exists())
    
    def test_extract_directory(self):
        """测试目录直接返回。"""
        test_dir = self.test_dir / "test_dir"
        test_dir.mkdir()
        (test_dir / "test.txt").write_text("test")
        
        # 目录应该直接返回
        result = importer.extract(test_dir, self.work_dir)
        self.assertEqual(result, test_dir)
    
    def test_find_mod_roots_single(self):
        """测试单个 mod 根目录查找。"""
        # 创建测试结构
        mod_dir = self.work_dir / "mod1"
        mod_dir.mkdir()
        (mod_dir / "test.ini").write_text("[test]")
        
        roots = importer.find_mod_roots(mod_dir)
        self.assertEqual(len(roots), 1)
        self.assertEqual(roots[0], mod_dir)
    
    def test_find_mod_roots_multiple(self):
        """测试多个 mod 根目录查找。"""
        # 创建测试结构
        mod1_dir = self.work_dir / "mod1"
        mod1_dir.mkdir()
        (mod1_dir / "test1.ini").write_text("[test1]")
        
        mod2_dir = self.work_dir / "mod2"
        mod2_dir.mkdir()
        (mod2_dir / "test2.ini").write_text("[test2]")
        
        # 创建包含两个 mod 的目录
        parent_dir = self.work_dir / "parent"
        shutil.copytree(str(mod1_dir), str(parent_dir / "mod1"))
        shutil.copytree(str(mod2_dir), str(parent_dir / "mod2"))
        
        roots = importer.find_mod_roots(parent_dir)
        self.assertEqual(len(roots), 2)
        self.assertIn(parent_dir / "mod1", roots)
        self.assertIn(parent_dir / "mod2", roots)
    
    def test_sanitize_mod_name(self):
        """测试 mod 名称清理。"""
        # 测试非法字符移除
        name = "test<>:\"/\\|?*file"
        result = importer.sanitize_mod_name(name)
        self.assertNotIn("<", result)
        self.assertNotIn(">", result)
        self.assertNotIn(":", result)
        self.assertNotIn('"', result)
        self.assertNotIn("/", result)
        self.assertNotIn("\\", result)
        self.assertNotIn("|", result)
        self.assertNotIn("?", result)
        self.assertNotIn("*", result)
        
        # 测试首尾空格和点移除
        name = "  test.file.  "
        result = importer.sanitize_mod_name(name)
        self.assertEqual(result, "test.file")
        
        # 测试长度限制
        long_name = "a" * 70
        result = importer.sanitize_mod_name(long_name)
        self.assertTrue(len(result) <= 60)
        self.assertTrue(result.endswith("..."))
        
        # 测试空名称
        result = importer.sanitize_mod_name("")
        self.assertEqual(result, "Mod")
    
    def test_unique_mod_name(self):
        """测试唯一 mod 名称生成。"""
        # 测试无冲突
        name = importer.unique_mod_name(self.mods_dir, "test")
        self.assertEqual(name, "test")
        
        # 测试有冲突
        (self.mods_dir / "test").mkdir()
        name = importer.unique_mod_name(self.mods_dir, "test")
        self.assertEqual(name, "test_2")
        
        # 测试多个冲突
        (self.mods_dir / "test_2").mkdir()
        name = importer.unique_mod_name(self.mods_dir, "test")
        self.assertEqual(name, "test_3")
    
    def test_install_mod_new(self):
        """测试安装新 mod。"""
        # 创建源 mod
        src_dir = self.test_dir / "src_mod"
        src_dir.mkdir()
        (src_dir / "test.ini").write_text("[test]")
        
        # 安装
        result = importer.install_mod(src_dir, self.mods_dir, "test_mod")
        
        self.assertTrue(result["ok"])
        self.assertTrue((self.mods_dir / "test_mod").exists())
        self.assertEqual(result["path"], str(self.mods_dir / "test_mod"))
    
    def test_install_mod_conflict_replace(self):
        """测试 mod 冲突 - 替换模式。"""
        # 创建已存在的 mod
        existing_dir = self.mods_dir / "existing"
        existing_dir.mkdir()
        (existing_dir / "existing.ini").write_text("[existing]")
        
        # 创建源 mod
        src_dir = self.test_dir / "src_mod"
        src_dir.mkdir()
        (src_dir / "new.ini").write_text("[new]")
        
        # 安装（替换模式）
        result = importer.install_mod(src_dir, self.mods_dir, "existing", conflict="replace")
        
        self.assertTrue(result["ok"])
        self.assertTrue((self.mods_dir / "existing").exists())
        self.assertTrue((self.mods_dir / "_backups").exists())
        self.assertTrue((self.mods_dir / "_backups").is_dir())
    
    def test_install_mod_conflict_skip(self):
        """测试 mod 冲突 - 跳过模式。"""
        # 创建已存在的 mod
        existing_dir = self.mods_dir / "existing"
        existing_dir.mkdir()
        (existing_dir / "existing.ini").write_text("[existing]")
        
        # 创建源 mod
        src_dir = self.test_dir / "src_mod"
        src_dir.mkdir()
        (src_dir / "new.ini").write_text("[new]")
        
        # 安装（跳过模式）
        result = importer.install_mod(src_dir, self.mods_dir, "existing", conflict="skip")
        
        self.assertFalse(result["ok"])
        self.assertIn("已存在，已跳过", result["message"])
    
    def test_set_enabled_enable(self):
        """测试启用 mod。"""
        # 创建禁用的 mod
        mod_dir = self.mods_dir / "disabled_mod"
        mod_dir.mkdir()
        (mod_dir / "DISABLED_test.ini").write_text("[test]")
        
        # 创建清单
        manifest_file = mod_dir / ".modmaster_enabled.json"
        manifest_file.write_text('["DISABLED_test.ini"]')
        
        # 启用
        result = importer.set_enabled(mod_dir, True)
        
        self.assertTrue(result["ok"])
        self.assertTrue((mod_dir / "test.ini").exists())
        self.assertFalse(manifest_file.exists())
    
    def test_set_enabled_disable(self):
        """测试禁用 mod。"""
        # 创建启用的 mod
        mod_dir = self.mods_dir / "enabled_mod"
        mod_dir.mkdir()
        (mod_dir / "test.ini").write_text("[test]")
        
        # 禁用
        result = importer.set_enabled(mod_dir, False)
        
        self.assertTrue(result["ok"])
        self.assertTrue((mod_dir / "DISABLED_test.ini").exists())
        self.assertTrue((mod_dir / ".modmaster_enabled.json").exists())
    
    def test_list_installed(self):
        """测试列出已安装的 mod。"""
        # 创建测试 mod
        mod1_dir = self.mods_dir / "mod1"
        mod1_dir.mkdir()
        (mod1_dir / "test1.ini").write_text("[test1]")
        
        mod2_dir = self.mods_dir / "mod2"
        mod2_dir.mkdir()
        (mod2_dir / "DISABLED_test2.ini").write_text("[test2]")
        
        # 列出
        installed = importer.list_installed(self.mods_dir)
        
        self.assertEqual(len(installed), 2)
        mod1_info = next((m for m in installed if m["name"] == "mod1"), None)
        mod2_info = next((m for m in installed if m["name"] == "mod2"), None)
        
        self.assertIsNotNone(mod1_info)
        self.assertTrue(mod1_info["enabled"])
        self.assertEqual(mod1_info["active_inis"], 1)
        
        self.assertIsNotNone(mod2_info)
        self.assertFalse(mod2_info["enabled"])
        self.assertEqual(mod2_info["disabled_inis"], 1)


if __name__ == '__main__':
    unittest.main()
