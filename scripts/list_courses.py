"""从「我的课程」自动抓取未完成课程，生成 batch_learn.py 可直接使用的清单。

前提：用户已把要学的课程加入「我的课程」。默认只取「未学习」+「学习中」两个标签页；
加 --include-done 才把「已完成」也列进来。

输出格式与 assets/courses.example.json 一致：
[
  {"guid": "课程GUID", "name": "课程名", "hours": 1.5}
]
"""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amac_env import BASE, chrome_path

CHROME = chrome_path()
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
GUID_RE = re.compile(
    r"(?:courseGuid=|/learn/)([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-"
    r"[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})")
CARD_SEL = ".course-item, .study-project-card, .my-course-item, .course-card, li"
INCOMPLETE_TABS = ["未学习", "学习中"]
ALL_TABS = INCOMPLETE_TABS + ["已完成"]


def _node_text(node):
    try:
        return (node.inner_text() or "").strip()
    except Exception:
        return ""


def parse_card(card, tab):
    """从课程卡片里提取 guid / 名称 / 学时。解析失败返回 None。"""
    text = _node_text(card)
    if not text or len(text) > 400:
        return None

    parts = []
    try:
        parts = [a.get_attribute("href") or "" for a in card.query_selector_all("a")]
    except Exception:
        pass
    try:
        parts.append(card.get_attribute("outerHTML") or "")
    except Exception:
        pass

    guid = None
    for src in parts:
        m = GUID_RE.search(src)
        if m:
            guid = m.group(1)
            break
    if not guid and not any(k in text for k in ("学时", "已学", "有效期")):
        return None

    name = ""
    for sel in (".course-name", ".name", "h3", "h4", ".title", "a"):
        try:
            el = card.query_selector(sel)
        except Exception:
            continue
        if not el:
            continue
        t = _node_text(el)
        if t and len(t) < 80:
            name = t
            break
    if not name:
        lines = [x.strip() for x in text.splitlines() if x.strip()]
        lines = [x for x in lines if not re.search(r"学时|已学|有效期|继续学习|开始学习", x)]
        name = lines[0] if lines else text[:40]

    m = re.search(r"(\d+(?:\.\d+)?)\s*学时", text)
    hours = float(m.group(1)) if m else 0
    return {
        "guid": guid,
        "name": name.replace("|", "/")[:100],
        "hours": hours,
        "status": tab,
        "text": " | ".join(x.strip() for x in text.splitlines() if x.strip())[:160],
    }


def click_tab(page, tab):
    """点标签页；精确文本优先，兼容多个同名元素。"""
    try:
        loc = page.get_by_text(tab, exact=True).first
        if loc.count():
            loc.click(timeout=5000)
            return True
    except Exception:
        pass
    try:
        page.evaluate("""(t) => {
            const els = [...document.querySelectorAll('a,span,div,li,button')];
            const el = els.find(e => (e.innerText || '').trim() === t);
            if (el) el.click();
        }""", tab)
        return True
    except Exception:
        return False


def check_login(page):
    """会话有效性只认平台 check-bar 的 isLogin，不靠 cookie 或 URL 猜。"""
    try:
        r = page.evaluate("""async () => {
            const resp = await fetch('/index/check-bar', {credentials: 'include'});
            return await resp.json();
        }""")
        if int((r.get("data") or {}).get("isLogin") or 0) == 1:
            return True
    except Exception:
        pass
    return False


def fetch_courses(state_file="amac_state.json", include_done=False):
    """返回 (课程列表, 页面中出现的全部 GUID)。会话失效时抛 RuntimeError。"""
    if not os.path.exists(state_file):
        raise RuntimeError(f"会话文件不存在: {state_file}；请先运行 amac_sms_login.py")

    state = json.load(open(state_file, encoding="utf-8"))
    prof = os.path.join(tempfile.gettempdir(), "amac_list")
    shutil.rmtree(prof, ignore_errors=True)
    os.makedirs(prof, exist_ok=True)

    seen_guids = set()
    courses = []
    tabs = ALL_TABS if include_done else INCOMPLETE_TABS

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            prof, executable_path=CHROME, headless=True, args=["--no-sandbox"],
            viewport={"width": 1600, "height": 1000}, locale="zh-CN", user_agent=UA)
        try:
            ctx.add_cookies(state["cookies"])
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

            def on_response(r):
                m = GUID_RE.search(r.url or "")
                if m:
                    seen_guids.add(m.group(1))

            page.on("response", on_response)
            page.goto(BASE + "/my", wait_until="domcontentloaded", timeout=60000)
            if not check_login(page):
                raise RuntimeError(
                    "会话已失效（isLogin=0）。请先运行 python scripts/amac_sms_login.py "
                    "--state <会话文件> 重新登录；不要把别人的 state 拿来用。")
            page.wait_for_timeout(3500)

            for tab in tabs:
                if not click_tab(page, tab):
                    print(f"  警告：未找到标签「{tab}」，跳过")
                    continue
                page.wait_for_timeout(2500)
                for card in page.query_selector_all(CARD_SEL):
                    row = parse_card(card, tab)
                    if not row or not row["guid"]:
                        continue
                    if row["guid"] in {c["guid"] for c in courses}:
                        continue
                    courses.append(row)

            # 兜底：DOM 没抓到但请求里出现过的 GUID，补一条占位记录
            known = {c["guid"] for c in courses}
            for g in sorted(seen_guids):
                if g not in known:
                    courses.append({"guid": g, "name": g[:8], "hours": 0,
                                    "status": "未知(请求捕获)", "text": ""})
        finally:
            ctx.close()

    return courses, sorted(seen_guids)


def write_courses(courses, out_file):
    """只写 batch_learn 需要的三个字段，保持与 courses.example.json 一致。"""
    data = [{"guid": c["guid"], "name": c["name"], "hours": c["hours"]}
            for c in courses if c.get("guid")]
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description="从我的课程抓取未完成课程，生成课程清单")
    ap.add_argument("--state", default="amac_state.json")
    ap.add_argument("--out", default="courses.json", help="输出清单路径")
    ap.add_argument("--include-done", action="store_true", help="连已完成课程也列出")
    ap.add_argument("--no-write", action="store_true", help="只打印，不写清单")
    ap.add_argument("--json", action="store_true", help="把清单打到 stdout")
    a = ap.parse_args(argv)

    try:
        courses, guids = fetch_courses(a.state, include_done=a.include_done)
    except (RuntimeError, OSError, ValueError) as e:
        print(f"抓取失败：{e}", file=sys.stderr)
        return 2

    print(f"\n=== 我的课程：{len(courses)} 门 ===")
    for c in courses:
        print(f"  [{c['status']}] {c['guid']}  {c['name']}  ({c['hours']} 学时)")
    print(f"=== 请求中出现的 GUID {len(guids)} 个 ===")

    if a.json:
        print(json.dumps([{k: c[k] for k in ("guid", "name", "hours")} for c in courses],
                         ensure_ascii=False, indent=2))
    if not a.no_write:
        data = write_courses(courses, a.out)
        print(f"已写入 {a.out}（{len(data)} 门）")
        if not a.include_done:
            print("提示：只抓了「未学习」「学习中」。要先在平台把要学的课程加入「我的课程」。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
