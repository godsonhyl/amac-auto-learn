"""批量核对课程完成状态（headless，只读，不影响正在播放的窗口）。

输出每门课逐章节的 OK / -- 明细与小计，末尾给出总学时汇总。

用法:
    python check_all.py                         # 读 courses.json
    python check_all.py --guid <GUID>           # 只查一门
    python check_all.py --json progress.json    # 同时落盘机器可读结果
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amac_env import BASE, chrome_path


def read_chapters(pg, guid, wait=3500):
    pg.goto(f"{BASE}/learn/{guid}", wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(wait)
    out = []
    for el in pg.query_selector_all("[data-jhx-res]"):
        try:
            attrs = el.evaluate(
                "e=>Object.fromEntries([...e.attributes].map(a=>[a.name,a.value]))")
            cls = attrs.get("class") or ""
            name = (el.inner_text() or "").strip().replace("\n", " ")
            out.append({
                "res_id": attrs.get("data-jhx-res"),
                "type": attrs.get("data-jhx-type"),
                "name": name[:40],
                "done": ("learnDone" in cls) and ("noLearnDone" not in cls),
            })
        except Exception:
            continue
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--courses", default="courses.json")
    ap.add_argument("--state", default="amac_state.json")
    ap.add_argument("--guid", default=None, help="只核对单门课程")
    ap.add_argument("--json", default=None, help="结果另存为 JSON")
    a = ap.parse_args()

    if a.guid:
        courses = [{"guid": a.guid, "name": a.guid[:8], "hours": None}]
    else:
        if not os.path.exists(a.courses):
            print(f"找不到课程清单 {a.courses}，可用 --guid 单查，或从 "
                  f"assets/courses.example.json 复制一份")
            return 2
        courses = json.load(open(a.courses, encoding="utf-8"))

    try:
        state = json.load(open(a.state, encoding="utf-8"))
    except Exception as e:
        print(f"无法读取会话文件 {a.state}: {e}")
        return 2

    prof = os.path.join(tempfile.gettempdir(), "amac_check_" + str(os.getpid()))
    shutil.rmtree(prof, ignore_errors=True)
    os.makedirs(prof, exist_ok=True)

    report = []
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            prof, executable_path=chrome_path(), headless=True,
            args=["--no-sandbox", "--disable-backgrounding-occluded-windows"],
            viewport={"width": 1440, "height": 900}, locale="zh-CN")
        try:
            ctx.add_cookies(state["cookies"])
            pg = ctx.pages[0] if ctx.pages else ctx.new_page()
            for c in courses:
                chs = read_chapters(pg, c["guid"])
                done = sum(1 for x in chs if x["done"])
                total = len(chs)
                print(f"\n=== {c.get('name') or c['guid']} "
                      f"({c.get('hours', '?')} 学时) ===")
                for x in chs:
                    print(f"   {'OK ' if x['done'] else '-- '} "
                          f"type={x['type']} {x['name']}")
                print(f"   => {done}/{total} 完成")
                report.append({"guid": c["guid"], "name": c.get("name"),
                               "hours": c.get("hours"), "done": done,
                               "total": total, "complete": total > 0 and done == total,
                               "chapters": chs})
        finally:
            ctx.close()
    shutil.rmtree(prof, ignore_errors=True)

    ok = [r for r in report if r["complete"]]
    credited = sum(r["hours"] or 0 for r in ok)
    planned = sum(r["hours"] or 0 for r in report)
    print(f"\n===== 汇总 =====")
    print(f"  课程 {len(ok)}/{len(report)} 门完成；学时 {credited:g}/{planned:g}")
    for r in report:
        if not r["complete"]:
            print(f"  未完成: {r['name']} ({r['done']}/{r['total']})")

    if a.json:
        json.dump(report, open(a.json, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print(f"  明细已写入 {a.json}")
    return 0 if len(ok) == len(report) else 1


if __name__ == "__main__":
    sys.exit(main())
