"""musicdl 命令行入口（包装版）。

与 `musicdl` 命令功能完全一致，唯一区别：把日志目录从
%LOCALAPPDATA%\\zcjin\\musicdl\\Logs 重定向到本文件夹下的 musicdl_logs，
避免在受限环境（如 DSH 沙箱）中没有写入权限而启动失败。
"""
import os
import sys

import platformdirs

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, 'musicdl_logs')
os.makedirs(LOG_DIR, exist_ok=True)
platformdirs.user_log_dir = lambda *args, **kwargs: LOG_DIR

from musicdl.musicdl import MusicClientCMD  # noqa: E402

if __name__ == '__main__':
    sys.exit(MusicClientCMD() or 0)
