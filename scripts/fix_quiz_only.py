"""无头补做指定课程的单元测验（不影响前台课件播放）。

只做题、不播视频；做完自动调用 verify_one.py 复核。

用法:
    python fix_quiz_only.py <GUID> [state_file]
    python fix_quiz_only.py <GUID> --state amac_state.json --no-verify
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amac_study import AmacLearner, log
from amac_env import script


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("guid", help="课程 GUID（或 /learn/<GUID> 中的 GUID）")
    ap.add_argument("state", nargs="?", default="amac_state.json")
    ap.add_argument("--speed", type=float, default=2.0)
    ap.add_argument("--no-verify", action="store_true", help="跳过完成度复核")
    a = ap.parse_args()

    L = AmacLearner(speed=a.speed, headless=True, state_file=a.state)
    try:
        L.start_browser()
        if not L.require_login():
            log("会话已失效，请先运行 amac_sms_login.py")
            return 2
        L.study_course(a.guid, quiz_only=True)
    finally:
        L.close()

    if a.no_verify:
        return 0
    r = subprocess.run([sys.executable, script("verify_one.py"), a.guid, a.state],
                       capture_output=True, text=True, timeout=180)
    out = (r.stdout or "").strip()
    print("复核:", out.splitlines()[0] if out else "无输出")
    return 0 if out.startswith("COMPLETE ") else 1


if __name__ == "__main__":
    sys.exit(main())
