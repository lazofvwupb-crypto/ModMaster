"""game.py 模块测试。"""
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modmaster import game


class TestGame(unittest.TestCase):
    @patch('modmaster.game.subprocess.run')
    def test_is_game_running(self, mock_run):
        """测试检测游戏是否运行。"""
        # 模拟游戏正在运行
        mock_run.return_value.stdout = "GenshinImpact.exe          12345 Services ..."
        
        result = game.is_game_running()
        self.assertTrue(result)
        
        # 模拟游戏未运行
        mock_run.return_value.stdout = "notepad.exe                 67890 Services ..."
        
        result = game.is_game_running()
        self.assertFalse(result)
    
    @patch('modmaster.game.subprocess.run')
    def test_is_loader_running(self, mock_run):
        """测试检测 Loader 是否运行。"""
        # 模拟 Loader 正在运行
        mock_run.return_value.stdout = "3DMigoto Loader.exe         12345 Services ..."
        
        result = game.is_loader_running()
        self.assertTrue(result)
        
        # 模拟 Loader 未运行
        mock_run.return_value.stdout = "notepad.exe                 67890 Services ..."
        
        result = game.is_loader_running()
        self.assertFalse(result)
    
    @patch('modmaster.game.is_game_running')
    @patch('modmaster.game.is_loader_running')
    @patch('modmaster.game.subprocess.run')
    def test_launch_game_success(self, mock_run, mock_loader, mock_game):
        """测试成功启动游戏。"""
        mock_game.return_value = False
        mock_loader.return_value = False
        mock_run.return_value.returncode = 0
        
        result, message = game.launch_game()
        
        self.assertTrue(result)
        self.assertEqual(message, "游戏启动成功")
    
    @patch('modmaster.game.is_game_running')
    def test_launch_game_already_running(self, mock_game):
        """测试游戏已在运行。"""
        mock_game.return_value = True
        
        result, message = game.launch_game()
        
        self.assertFalse(result)
        self.assertEqual(message, "游戏已在运行")
    
    @patch('modmaster.game.is_game_running')
    @patch('modmaster.game.is_loader_running')
    def test_launch_game_loader_running(self, mock_loader, mock_game):
        """测试 Loader 已在运行。"""
        mock_game.return_value = False
        mock_loader.return_value = True
        
        result, message = game.launch_game()
        
        self.assertFalse(result)
        self.assertEqual(message, "3DMigoto Loader 已在运行")
    
    @patch('modmaster.game.is_game_running')
    @patch('modmaster.game.subprocess.run')
    def test_launch_game_failure(self, mock_run, mock_game):
        """测试启动失败。"""
        mock_game.return_value = False
        mock_run.return_value.returncode = 1
        mock_run.return_value.stderr = "Error: Failed to start"
        
        result, message = game.launch_game()
        
        self.assertFalse(result)
        self.assertIn("启动失败", message)
    
    @patch('modmaster.game.is_game_running')
    @patch('modmaster.game.ctypes.windll.user32.FindWindowW')
    @patch('modmaster.game.ctypes.windll.user32.PostMessageW')
    def test_send_reload_key_success(self, mock_post, mock_find, mock_game):
        """测试成功发送刷新键。"""
        mock_game.return_value = True
        mock_find.return_value = 12345  # 模拟窗口句柄
        
        result, message = game.send_reload_key()
        
        self.assertTrue(result)
        self.assertEqual(message, "已发送刷新键")
        self.assertEqual(mock_post.call_count, 2)  # KEYDOWN + KEYUP
    
    @patch('modmaster.game.is_game_running')
    def test_send_reload_key_game_not_running(self, mock_game):
        """测试游戏未运行时发送刷新键。"""
        mock_game.return_value = False
        
        result, message = game.send_reload_key()
        
        self.assertFalse(result)
        self.assertEqual(message, "游戏未运行，无法发送刷新键")
    
    @patch('modmaster.game.is_game_running')
    @patch('modmaster.game.ctypes.windll.user32.FindWindowW')
    def test_send_reload_key_window_not_found(self, mock_find, mock_game):
        """测试未找到游戏窗口。"""
        mock_game.return_value = True
        mock_find.return_value = 0  # 模拟未找到窗口
        
        result, message = game.send_reload_key()
        
        self.assertFalse(result)
        self.assertEqual(message, "未找到原神窗口")
    
    @patch('modmaster.game.is_game_running')
    @patch('modmaster.game.is_loader_running')
    @patch('modmaster.game._get_game_pid')
    def test_status(self, mock_pid, mock_loader, mock_game):
        """测试获取游戏状态。"""
        mock_game.return_value = True
        mock_loader.return_value = False
        mock_pid.return_value = 12345
        
        status = game.status()
        
        self.assertTrue(status["game_running"])
        self.assertFalse(status["loader_running"])
        self.assertEqual(status["game_pid"], 12345)
        self.assertIn("mods_dir", status)
        self.assertIn("game_exe", status)
    
    @patch('modmaster.game.subprocess.run')
    def test_get_game_pid(self, mock_run):
        """测试获取游戏进程 ID。"""
        # 模拟输出包含 PID
        mock_run.return_value.stdout = """Image Name                     PID Session Name        Session#    Mem Usage
GenshinImpact.exe              12345 Console                 1      100 MB"""
        
        pid = game._get_game_pid()
        self.assertEqual(pid, 12345)
        
        # 模拟输出不包含 PID
        mock_run.return_value.stdout = "No processes found"
        
        pid = game._get_game_pid()
        self.assertIsNone(pid)


if __name__ == '__main__':
    unittest.main()
