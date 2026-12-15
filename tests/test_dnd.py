"""dnd.py 模块测试。"""
import sys
import unittest
from unittest.mock import patch, MagicMock
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modmaster import dnd


class TestDND(unittest.TestCase):
    def test_parse_drop_data(self):
        """测试解析拖拽数据。"""
        # 测试单个路径
        data = "{C:\\path\\to\\file.txt}"
        result = dnd.parse_drop_data(data)
        self.assertEqual(result, ["C:\\path\\to\\file.txt"])
        
        # 测试多个路径
        data = "{C:\\path1\\file1.txt} {C:\\path2\\file2.txt}"
        result = dnd.parse_drop_data(data)
        self.assertEqual(len(result), 2)
        self.assertIn("C:\\path1\\file1.txt", result)
        self.assertIn("C:\\path2\\file2.txt", result)
        
        # 测试空数据
        result = dnd.parse_drop_data("")
        self.assertEqual(result, [])

    def test_parse_drop_data_spaces_and_multi(self):
        """带空格路径、多个路径、无花括号路径。"""
        data = "{C:\\my folder\\a b.zip} {D:\\two words\\c.zip}"
        result = dnd.parse_drop_data(data)
        self.assertEqual(result, ["C:\\my folder\\a b.zip", "D:\\two words\\c.zip"])

        # 无花括号的多个路径
        result = dnd.parse_drop_data("C:/mods/a.zip D:/mods/b.7z")
        self.assertEqual(result, ["C:/mods/a.zip", "D:/mods/b.7z"])

        # 无花括号的单个路径
        result = dnd.parse_drop_data("C:/mods/a.zip")
        self.assertEqual(result, ["C:/mods/a.zip"])

        # file:// 前缀
        result = dnd.parse_drop_data("file:///C:/mods/a.zip")
        self.assertEqual(result, ["C:/mods/a.zip"])

        # 去重保持顺序
        result = dnd.parse_drop_data("{C:\\a.zip} {C:\\a.zip} {C:\\b.zip}")
        self.assertEqual(result, ["C:\\a.zip", "C:\\b.zip"])
        
        # 无效数据应被过滤
        result = dnd.parse_drop_data("invalid data")
        self.assertEqual(result, [])
    
    @patch('modmaster.dnd.HAS_TKINTER_DND', True)
    @patch('modmaster.dnd.dnd')
    def test_enable_dnd_success(self, mock_dnd):
        """测试成功启用拖拽功能。"""
        # 模拟 tkinter 组件
        widget = MagicMock()
        mock_dnd.DND_FILES = "DND_FILES"
        
        # 模拟回调
        callback = MagicMock()
        
        # 启用拖拽
        result = dnd.enable_dnd(widget, callback)
        
        self.assertTrue(result)
        widget.drop_target_register.assert_called_once_with("DND_FILES")
        widget.dnd_bind.assert_called_once()
    
    @patch('modmaster.dnd.HAS_TKINTER_DND', False)
    def test_enable_dnd_unavailable(self):
        """测试拖拽功能不可用。"""
        # 模拟 tkinter 组件
        widget = MagicMock()
        
        # 模拟回调
        callback = MagicMock()
        
        # 尝试启用拖拽
        result = dnd.enable_dnd(widget, callback)
        
        self.assertFalse(result)
    
    def test_is_available(self):
        """测试检查拖拽功能可用性。"""
        # 测试可用
        with patch('modmaster.dnd.HAS_TKINTER_DND', True):
            self.assertTrue(dnd.is_available())
        
        # 测试不可用
        with patch('modmaster.dnd.HAS_TKINTER_DND', False):
            self.assertFalse(dnd.is_available())
    
    @patch('modmaster.dnd.HAS_TKINTER_DND', True)
    @patch('modmaster.dnd.dnd')
    def test_create_root(self, mock_dnd):
        """测试创建支持 DND 的根窗口。"""
        result = dnd.create_root()
        
        self.assertIsNotNone(result)
        mock_dnd.Tk.assert_called_once()
    
    @patch('modmaster.dnd.HAS_TKINTER_DND', False)
    def test_create_root_unavailable(self):
        """测试在不可用时创建根窗口。"""
        with self.assertRaises(RuntimeError):
            dnd.create_root()
    
    @patch('modmaster.dnd.HAS_TKINTER_DND', False)
    @patch('modmaster.dnd.subprocess')
    def test_install_tkinterdnd_success(self, mock_subprocess):
        """测试成功安装 tkinterdnd2。"""
        mock_run = MagicMock()
        mock_run.return_value.returncode = 0
        mock_subprocess.run = mock_run
        
        result = dnd.install_tkinterdnd()
        self.assertTrue(result)
    
    @patch('modmaster.dnd.HAS_TKINTER_DND', True)
    def test_install_tkinterdnd_already_installed(self):
        """测试 tkinterdnd2 已安装。"""
        result = dnd.install_tkinterdnd()
        self.assertTrue(result)
    
    @patch('modmaster.dnd.HAS_TKINTER_DND', False)
    @patch('modmaster.dnd.subprocess')
    def test_install_tkinterdnd_failure(self, mock_subprocess):
        """测试安装 tkinterdnd2 失败。"""
        mock_run = MagicMock()
        mock_run.return_value.returncode = 1
        mock_subprocess.run = mock_run
        
        result = dnd.install_tkinterdnd()
        self.assertFalse(result)


if __name__ == '__main__':
    unittest.main()
