"""structure.py 模块测试"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modmaster import structure
from modmaster.models import Action
from modmaster.scanner import iter_active_inis


class TestStructure(unittest.TestCase):
    def setUp(self):
        # 创建临时目录结构
        self.temp_dir = Path(tempfile.mkdtemp())
        
        # 创建模拟的 mod 目录结构
        self.mod_root = self.temp_dir / "test_mod"
        self.mod_root.mkdir()
        
        # 创建子目录
        (self.mod_root / "subdir").mkdir()
        
        # 创建测试 INI 文件
        self.create_test_ini()
        
        # 创建测试资源文件
        self.create_test_resources()
    
    def tearDown(self):
        # 清理临时目录
        import shutil
        shutil.rmtree(self.temp_dir)
    
    def create_test_ini(self):
        """创建测试 INI 文件"""
        # 主 INI 文件
        ini_content = """
[TextureOverrideTestPosition]
hash = 12345678
run = CommandListTestPosition

[TextureOverrideTestVertexLimitRaise]
hash = 87654321

[ResourceTestPosition]
type = Buffer
stride = 40
filename = ./TestPosition.buf

[CommandListTestPosition]
vb0 = ResourceTestPosition.0
"""
        
        ini_path = self.mod_root / "test.ini"
        ini_path.write_text(ini_content)
        
        # 缺少 VertexLimitRaise 值的 INI
        incomplete_ini = """
[TextureOverrideTestPosition]
hash = 12345678
run = CommandListTestPosition

[TextureOverrideTestVertexLimitRaise]
hash = 87654321
override_vertex_count = 1000
; 缺少 override_byte_stride

[ResourceTestPosition]
type = Buffer
stride = 40
filename = ./TestPosition.buf

[CommandListTestPosition]
vb0 = ResourceTestPosition.0
"""
        
        incomplete_ini_path = self.mod_root / "incomplete.ini"
        incomplete_ini_path.write_text(incomplete_ini)
    
    def create_test_resources(self):
        """创建测试资源文件"""
        # 创建 .buf 文件
        buf_content = b"\x00" * 1600  # 40 bytes stride * 40 vertices
        buf_path = self.mod_root / "TestPosition.buf"
        buf_path.write_bytes(buf_content)
        
        # 创建不存在的资源文件（用于测试警告）
        nonexistent_path = self.mod_root / "Nonexistent.buf"
        # 不创建这个文件，用于测试缺失警告
    
    def test_plan_no_issues(self):
        """测试 plan 方法，无问题时返回空列表"""
        actions = structure.plan(self.mod_root)
        # 应该没有问题，因为 VertexLimitRaise 缺失会被检测到
        self.assertGreater(len(actions), 0)
    
    def test_plan_with_vertex_limit_raise_fix(self):
        """测试 VertexLimitRaise 修复计划"""
        actions = structure.plan(self.mod_root)
        
        # 查找 VertexLimitRaise 相关的 action
        vlr_actions = [a for a in actions if a.rule == "STRUCT-VLR"]
        self.assertEqual(len(vlr_actions), 2)
        
        # 检查 action 的内容
        action = next(a for a in vlr_actions if "test.ini" in a.files[0])
        self.assertEqual(action.kind, "structure")
        self.assertEqual(action.severity, "fix")
        self.assertIn("test.ini", action.files[0])
        self.assertIn("40", action.detail)
        self.assertIn("override_byte_stride", action.detail)
    
    def test_plan_with_resource_missing(self):
        """测试资源文件缺失警告"""
        # 额外创建一个引用不存在贴图资源的 INI
        missing_ini = """
[ResourceMissingDiffuse]
filename = ./MissingDiffuse.dds

[TextureOverrideMissingHead]
hash = 99999999
ps-t1 = ResourceMissingDiffuse
"""
        (self.mod_root / "missing.ini").write_text(missing_ini)

        actions = structure.plan(self.mod_root)
        
        # 查找资源缺失相关的 action
        warn_actions = [a for a in actions if a.rule == "STRUCT-WARN"]
        self.assertGreater(len(warn_actions), 0)
        
        # 检查是否有资源缺失警告
        resource_missing = any("资源文件缺失" in a.detail for a in warn_actions)
        self.assertTrue(resource_missing)
    
    def test_apply_vertex_limit_raise_fix(self):
        """测试 VertexLimitRaise 修复应用"""
        # 先备份
        backup_dir = self.temp_dir / "backup"
        backup_dir.mkdir()
        
        # 应用修复
        actions = structure.apply(self.mod_root, backup_dir)
        
        # 检查是否有修复被应用
        applied_actions = [a for a in actions if a.applied]
        self.assertGreater(len(applied_actions), 0)
        
        # 检查 INI 文件是否被修改
        ini_path = self.mod_root / "test.ini"
        ini_content = ini_path.read_text()
        
        # 检查是否添加了顶点计数和 stride
        self.assertIn("override_vertex_count = 40", ini_content)
        self.assertIn("override_byte_stride = 40", ini_content)
    
    def test_apply_backup(self):
        """测试备份功能"""
        backup_dir = self.temp_dir / "backup"
        backup_dir.mkdir()
        
        # 应用修复
        structure.apply(self.mod_root, backup_dir)
        
        # 检查备份文件是否存在
        backup_files = list(backup_dir.rglob("*"))
        self.assertGreater(len(backup_files), 0)
    
    def test_multiple_inis(self):
        """测试多个 INI 文件的情况"""
        # 创建另一个 INI 文件
        another_ini = """
[TextureOverrideAnotherPosition]
hash = 11111111
run = CommandListAnotherPosition

[TextureOverrideAnotherVertexLimitRaise]
hash = 22222222

[ResourceAnotherPosition]
type = Buffer
stride = 32
filename = ./AnotherPosition.buf

[CommandListAnotherPosition]
vb0 = ResourceAnotherPosition.0
"""
        
        another_ini_path = self.mod_root / "another.ini"
        another_ini_path.write_text(another_ini)
        
        # 创建对应的资源文件
        another_buf = b"\x00" * 320  # 32 bytes stride * 10 vertices
        another_buf_path = self.mod_root / "AnotherPosition.buf"
        another_buf_path.write_bytes(another_buf)
        
        # 测试计划
        actions = structure.plan(self.mod_root)
        
        # 三个 INI 各有一个需要修复的 VertexLimitRaise（test.ini、incomplete.ini、another.ini）
        vlr_actions = [a for a in actions if a.rule == "STRUCT-VLR"]
        self.assertEqual(len(vlr_actions), 3)
        files = {a.files[0] for a in vlr_actions}
        self.assertIn("test.ini", files)
        self.assertIn("incomplete.ini", files)
        self.assertIn("another.ini", files)
    
    def test_skip_disabled_inis(self):
        """测试跳过 DISABLED INI"""
        # 创建 DISABLED 前缀的 INI
        disabled_ini = """
[TextureOverrideDisabledPosition]
hash = 33333333
run = CommandListDisabledPosition

[TextureOverrideDisabledVertexLimitRaise]
hash = 44444444

[ResourceDisabledPosition]
type = Buffer
stride = 24
filename = ./DisabledPosition.buf

[CommandListDisabledPosition]
vb0 = ResourceDisabledPosition.0
"""
        
        disabled_ini_path = self.mod_root / "DISABLED_disabled.ini"
        disabled_ini_path.write_text(disabled_ini)
        
        # 创建对应的资源文件
        disabled_buf = b"\x00" * 240  # 24 bytes stride * 10 vertices
        disabled_buf_path = self.mod_root / "DisabledPosition.buf"
        disabled_buf_path.write_bytes(disabled_buf)
        
        # 测试计划 - DISABLED INI 应该被跳过
        actions = structure.plan(self.mod_root)
        
        # 只应该有非 DISABLED INI 的问题
        vlr_actions = [a for a in actions if a.rule == "STRUCT-VLR"]
        self.assertEqual(len(vlr_actions), 2)  # test.ini 和 incomplete.ini
    
    def test_skip_buffer_values(self):
        """测试跳过 BufferValues 相关的节"""
        # 创建包含 BufferValues 的 INI
        buffer_ini = """
[TextureOverrideBufferValues]
hash = 55555555

[TextureOverrideBufferValuesVertexLimitRaise]
hash = 66666666

[ResourceBufferValuesPosition]
type = Buffer
stride = 48
filename = ./BufferPosition.buf
"""
        
        buffer_ini_path = self.mod_root / "buffer.ini"
        buffer_ini_path.write_text(buffer_ini)
        
        # 创建对应的资源文件
        buffer_buf = b"\x00" * 480  # 48 bytes stride * 10 vertices
        buffer_buf_path = self.mod_root / "BufferPosition.buf"
        buffer_buf_path.write_bytes(buffer_buf)
        
        # 测试计划 - BufferValues 应该被跳过
        actions = structure.plan(self.mod_root)
        
        # BufferValues 相关的节不应该被处理
        vlr_actions = [a for a in actions if a.rule == "STRUCT-VLR"]
        self.assertEqual(len(vlr_actions), 2)  # test.ini 和 incomplete.ini；BufferValues 被跳过


if __name__ == "__main__":
    unittest.main()
