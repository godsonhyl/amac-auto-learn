"""抓取个人中心全部课程（未学/学习中/已完成）+ 每门的 GUID"""
from playwright.sync_api import sync_playwright
import json, os, re, shutil, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amac_env import BASE, chrome_path

CHROME = chrome_path()
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def main(state_file="amac_state.json"):
    state = json.load(open(state_file, encoding="utf-8"))
    prof = os.path.join(tempfile.gettempdir(), "amac_list")
    shutil.rmtree(prof, ignore_errors=True); os.makedirs(prof, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(prof, executable_path=CHROME, headless=True,
            args=["--no-sandbox"], viewport={"width":1600,"height":1000}, locale="zh-CN", user_agent=UA)
        ctx.add_cookies(state["cookies"])
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()

        # 监听课程链接请求，收集 GUID（必须在 goto 之前挂上，否则会漏）
        guids = set()
        pg.on("response", lambda r: guids.add(r.url) if "courseGuid" in (r.url or "") else None)

        pg.goto(BASE + "/my", wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_timeout(3500)

        result = []
        for tab in ["未学习", "学习中", "已完成"]:
            try:
                el = pg.query_selector(f"text={tab}")
                if el:
                    el.click(); pg.wait_for_timeout(2500)
            except Exception:
                pass
            # 抓卡片
            cards = pg.query_selector_all(".course-item, .study-project-card, .my-course-item, .course-card, li")
            seen = set()
            for c in cards:
                try:
                    t = (c.inner_text() or "").strip()
                except Exception:
                    continue
                if not t or len(t) > 400 or t in seen:
                    continue
                if any(k in t for k in ["学时", "已学", "有效期"]):
                    seen.add(t)
                    link = c.query_selector("a[href*='courseGuid'], a[href*='/learn/']")
                    href = link.get_attribute("href") if link else None
                    m = re.search(r"courseGuid=([0-9A-Fa-f-]{36})", href or "")
                    if not m:
                        m = re.search(r"/learn/([0-9A-Fa-f-]{36})", href or "")
                    result.append({"tab": tab, "guid": m.group(1) if m else None,
                                   "text": " | ".join(x.strip() for x in t.split("\n") if x.strip())[:160]})
            # 兜底：从页面 HTML 抓 GUID
            html = pg.content()
            for g in re.findall(r"courseGuid=([0-9A-Fa-f]{8}-[0-9A-Fa-f-]{27})", html):
                guids.add(g)

        print(f"\n=== 课程卡片 {len(result)} 条 ===")
        for r in result:
            print(f"  [{r['tab']}] guid={r['guid']} :: {r['text']}")
        print(f"\n=== 页面中出现的 GUID {len(guids)} 个 ===")
        for g in sorted(guids):
            print("  ", g)
        ctx.close()
        return result, sorted(guids)

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="amac_state.json")
    a = ap.parse_args()
    main(a.state)
