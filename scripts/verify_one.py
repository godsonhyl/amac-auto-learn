"""校验单门课是否全部完成（含测验），输出 COMPLETE / INCOMPLETE

用法: python verify_one.py <GUID> [state_file]
退出码: 0 = 全部完成, 1 = 有未完成章节, 2 = 参数或会话异常

判定口径：优先读平台 API 的 isFinish（权威；DOM class 有滞后 bug），
API 不可用时才回退到 DOM class（含 learnDone 且不含 noLearnDone）。
不读日志、不看播放器状态。
"""
import json
import os
import shutil
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amac_env import BASE, chrome_path


def main():
    if len(sys.argv) < 2:
        print("INCOMPLETE (0/0) 用法: verify_one.py <GUID> [state_file]")
        return 2
    guid = sys.argv[1]
    state_file = sys.argv[2] if len(sys.argv) > 2 else "amac_state.json"
    try:
        state = json.load(open(state_file, encoding="utf-8"))
    except Exception as e:
        print(f"INCOMPLETE (0/0) 无法读取会话文件 {state_file}: {e}")
        return 2

    prof = os.path.join(tempfile.gettempdir(), "amac_v1_" + str(os.getpid()))
    shutil.rmtree(prof, ignore_errors=True)
    os.makedirs(prof, exist_ok=True)
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                prof, executable_path=chrome_path(), headless=True,
                args=["--no-sandbox", "--disable-backgrounding-occluded-windows"],
                viewport={"width": 1440, "height": 900}, locale="zh-CN")
            try:
                ctx.add_cookies(state["cookies"])
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                pg.goto(f"{BASE}/learn/{guid}", wait_until="domcontentloaded", timeout=60000)
                pg.wait_for_timeout(3500)
                # 平台 API 的 isFinish 是权威判定（DOM class 有滞后 bug）
                import amac_browser_api as BA
                finish_map = {}
                try:
                    sid = pg.evaluate(
                        "() => (window.mtsControll && window.mtsControll._initInfo || {}).studentId || null")
                    if sid:
                        chs, _ = BA.course_structure(pg, guid, sid)
                        for c in chs:
                            # isFinish: 0/1=未完成, 2=完成（平台实测口径）
                            finish_map[str(c["id"])] = int(c.get("isFinish") or 0) >= 2
                except Exception:
                    pass

                items = pg.query_selector_all("[data-jhx-res]")
                total = 0
                done = 0
                detail = []
                for el in items:
                    a = el.evaluate(
                        "e=>Object.fromEntries([...e.attributes].map(a=>[a.name,a.value]))")
                    res = a.get("data-jhx-res") or ""
                    cls = a.get("class") or ""
                    t = (el.inner_text() or "").strip().replace("\n", " ")[:30]
                    if res in finish_map:
                        d = finish_map[res]
                    else:
                        d = ("learnDone" in cls) and ("noLearnDone" not in cls)
                    total += 1
                    done += 1 if d else 0
                    detail.append(("OK" if d else "--") + t)
            finally:
                ctx.close()
    except Exception as e:
        print(f"INCOMPLETE (0/0) 校验异常: {e}")
        return 2

    ok = total > 0 and done == total
    print("COMPLETE" if ok else "INCOMPLETE", f"({done}/{total})", " | ".join(detail))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
