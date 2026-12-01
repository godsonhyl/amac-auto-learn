"""AMAC 批量学习调度器：逐课启动独立进程，失败重试，并用平台状态权威校验。

课程清单从 JSON 文件读取，格式见 assets/courses.example.json：
[
  {"guid": "课程GUID", "name": "课程名", "hours": 1.5}
]
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amac_study import log
from amac_env import script

# 单章实测节奏（3.0x + 片尾双轮）：约 40 分钟/学时。给 60 分钟/学时的预算，
# 下限 2 小时、上限 10 小时。原来固定 14400s，6 学时课会卡在超时边缘重跑。
MIN_TIMEOUT = 2 * 3600
MAX_TIMEOUT = 10 * 3600
SEC_PER_HOUR_CREDIT = 60 * 60


def course_timeout(hours):
    try:
        h = float(hours or 0)
    except (TypeError, ValueError):
        h = 0
    if h <= 0:
        return MIN_TIMEOUT
    return int(min(MAX_TIMEOUT, max(MIN_TIMEOUT, h * SEC_PER_HOUR_CREDIT)))


def verify_course_complete(guid, state):
    """调用 verify_one.py，按平台章节状态判断课程是否全部完成"""
    try:
        r = subprocess.run(
            [sys.executable, script("verify_one.py"), guid, state],
            capture_output=True, text=True, timeout=180)
        out = (r.stdout or "").strip()
        first = out.splitlines()[0].strip() if out else ""
        log(f"  校验结果: {first or '无输出'}")
        # INCOMPLETE 也包含 COMPLETE 子串，必须按首个 token 精确判断
        return first.startswith("COMPLETE ")
    except Exception as e:
        log("  校验异常:", e)
        return False


def run_one(c, speed, state):
    """单门课在独立子进程中运行（崩溃隔离 + 可断点续跑）"""
    log(f"########## 开始: {c['name']} ({c.get('hours', 0)} 学时) ##########")
    logfile = f"course_{c['guid'][:8]}.log"
    limit = course_timeout(c.get("hours"))
    log(f"  单次运行上限 {limit // 60} 分钟")
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    try:
        with open(logfile, "w", encoding="utf-8") as f:
            r = subprocess.run(
                [sys.executable, script("amac_study.py"), "--guid", c["guid"],
                 "--speed", str(speed), "--state", state],
                stdout=f, stderr=subprocess.STDOUT, env=env, timeout=limit)
        tail = open(logfile, encoding="utf-8", errors="ignore").read()[-3000:]
        if "Traceback" in tail:
            log("  学习过程中出现异常")
            return False
        # 权威判定：不信任日志关键词，只信平台校验
        return verify_course_complete(c["guid"], state)
    except subprocess.TimeoutExpired:
        log(f"  课程超时（{limit // 60} 分钟），进度已保存在平台，重试会续播")
        return False
    except Exception as e:
        log(f"  课程异常: {e}")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--courses", default="courses.json", help="课程清单 JSON 路径")
    ap.add_argument("--speed", type=float, default=2.0)
    ap.add_argument("--state", default="amac_state.json")
    ap.add_argument("--only", default=None, help="只跑 GUID 包含该字符串的课程")
    ap.add_argument("--max-retry", type=int, default=2)
    ap.add_argument("--no-skip-done", action="store_true", help="不跳过已完成课程")
    ap.add_argument("--auto", action="store_true",
                    help="自动从「我的课程」抓取未完成课程，写入 --courses 后开跑")
    a = ap.parse_args()

    if a.auto:
        from list_courses import fetch_courses, write_courses
        try:
            cs, _ = fetch_courses(a.state)
        except Exception as e:
            log(f"自动抓取课程失败：{e}")
            return 2
        if not cs:
            log("「我的课程」里没有未完成课程；请先把要学的课程加入我的课程")
            return 0
        write_courses(cs, a.courses)
        log(f"自动抓取到 {len(cs)} 门未完成课程，已写入 {a.courses}")

    if not os.path.exists(a.courses):
        log(f"课程清单不存在: {a.courses}")
        return 2
    with open(a.courses, encoding="utf-8") as f:
        courses = json.load(f)
    if a.only:
        courses = [c for c in courses if a.only.lower() in c["guid"].lower()]
    if not courses:
        log("没有待学课程")
        return 0

    results = []
    for i, c in enumerate(courses, 1):
        log(f"\n=========== [{i}/{len(courses)}] {c['name']} ===========")
        if not a.no_skip_done and verify_course_complete(c["guid"], a.state):
            log("  平台校验已全部完成，跳过")
            results.append({"name": c["name"], "guid": c["guid"], "ok": True})
            with open("batch_result.json", "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False, indent=2)
            continue

        ok = False
        for attempt in range(1, a.max_retry + 1):
            ok = run_one(c, a.speed, a.state)
            if ok:
                break
            log(f"第 {attempt} 次尝试未成功，5 秒后重试")
            time.sleep(5)
        results.append({"name": c["name"], "guid": c["guid"], "ok": ok})
        log(f"### 结果: {c['name']} -> {'成功' if ok else '失败'}")
        with open("batch_result.json", "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)

    log("\n===== 全部完成 =====")
    for r in results:
        log(f"  {'OK ' if r['ok'] else 'FAIL'} {r['name']}")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
