"""跨平台常量：Chrome 路径、站点地址、脚本目录。

所有脚本都从这里取 Chrome，避免把 Windows 路径写死在各处。
环境变量 AMAC_CHROME 优先级最高，可用来自定义浏览器可执行文件。
"""
import os

BASE = "https://peixun.amac.org.cn"
API_ROOT = "https://api-amac.ataschool.cn/"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# 按平台常见安装位置依次探测
_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]


def chrome_path():
    """返回 Chrome 可执行文件路径：环境变量 > 探测结果 > Windows 默认值"""
    env = os.environ.get("AMAC_CHROME")
    if env:
        return env
    for p in _CANDIDATES:
        if os.path.exists(p):
            return p
    return _CANDIDATES[0]


def script(name):
    """拼出同目录脚本的绝对路径（子进程调用用，不依赖 cwd）"""
    return os.path.join(SCRIPT_DIR, name)


def ensure_import_path():
    """把脚本目录加入 sys.path，保证从任意 cwd 启动都能 import 同目录模块"""
    import sys
    if SCRIPT_DIR not in sys.path:
        sys.path.insert(0, SCRIPT_DIR)
