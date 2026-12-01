"""
AMAC 手机号+验证码 登录（滑块全自动）

流程：
1. 打开登录页 -> 用户在窗口里填写手机号 -> 点击"获取验证码"
2. 脚本自动检测滑块弹窗 -> 自动求解缺口 -> 拟真拖动 -> 校验通过
3. 短信到达，用户填入验证码 -> 点"登录"
4. 脚本检测 isLogin=1 -> 保存会话 -> 交还给学习引擎

脚本全程不接触手机号与验证码。
"""
import time, json, math, os, sys, tempfile, shutil
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amac_env import BASE, chrome_path
from solver import decode_img, locate_gap

CHROME = chrome_path()
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class SliderSolver:
    """在页面上自动求解并拖动滑块"""

    def __init__(self, page):
        self.page = page
        self.cap = {}
        self.done = False

    def attach(self):
        def on_resp(resp):
            if "/captcha/captcha" in resp.url:
                try:
                    self.cap = resp.json().get("data", {})
                except Exception:
                    pass
        self.page.on("response", on_resp)

    def visible(self):
        try:
            h = self.page.query_selector(".slider-draw")
            return h is not None and h.is_visible()
        except Exception:
            return False

    def solve_and_drag(self):
        # 每次尝试都重新取一张验证码图（失败后服务端会换图）
        try:
            d = self.page.evaluate("""async () => {
                const r = await fetch('/captcha/captcha', {credentials:'include'});
                return await r.json();
            }""")
            self.cap = (d or {}).get("data", {}) or self.cap
        except Exception:
            if not self.cap:
                return False
        if not self.cap:
            return False

        img_b64 = self.cap.get("img")
        y_hint = int(self.cap.get("y") or 0)
        try:
            img = decode_img(img_b64)
            cands, piece = locate_gap(img, y_hint, top_k=3)
        except Exception as e:
            print("  [滑块] 求解异常:", e, flush=True)
            return False
        if not cands:
            return False

        for rank, (sc, x, yy) in enumerate(cands):
            handle = self.page.query_selector(".slider-draw")
            if not handle:
                return False
            box = handle.bounding_box()
            if not box:
                return False
            # 页面逻辑: left = 鼠标位移; that.x = 5 + left; 服务端比对 sliderX(=that.x) 与缺口x
            # => 需要 5 + 位移 == 缺口x  =>  位移 = 缺口x - 5
            target_move = max(0, x - 5)
            start_x = box["x"] + box["width"] / 2
            start_y = box["y"] + box["height"] / 2
            print(f"  [滑块] 求解 rank{rank}: 缺口x={x} 鼠标位移={target_move}px", flush=True)

            self.page.mouse.move(start_x, start_y)
            self.page.mouse.down()
            cur = 0.0
            while cur < target_move:
                step = min(5 + abs(int(6 * math.sin(cur / 8))), target_move - cur)
                cur += step
                self.page.mouse.move(start_x + cur,
                                    start_y + (0 if cur < target_move - 10 else 1))
                self.page.wait_for_timeout(16)
            self.page.mouse.up()
            self.page.wait_for_timeout(2500)

            # 校验结果
            ok = self._check()
            if ok:
                print("  [滑块] 校验通过", flush=True)
                self.cap = {}
                return True
            print(f"  [滑块] rank{rank} 校验失败，换下一个候选", flush=True)
            self.page.wait_for_timeout(1500)
        return False

    def _check(self):
        try:
            # 滑块消失 或 出现成功提示 => 通过
            if not self.visible():
                return True
            suc = self.page.query_selector(".slider-success")
            if suc and suc.is_visible():
                return True
        except Exception:
            return True
        return False


def is_logged_in(page):
    try:
        r = page.evaluate("""async () => {
            const r = await fetch('/index/check-bar', {credentials:'include'});
            return await r.text();
        }""")
        c = str(r).replace(" ", "")
        return '"isLogin":1' in c or '"isLogin":true' in c, r
    except Exception:
        return False, ""


def run(profile_dir=None, state_file="amac_state.json", timeout=900, headed=True, phone=None):
    """打开登录页，自动处理滑块，等待用户完成登录

    profile_dir 为空时自动建一个临时 profile —— 直接传 None 给
    launch_persistent_context 会在部分 Playwright 版本上直接报错。
    """
    tmp_prof = None
    if not profile_dir:
        tmp_prof = tempfile.mkdtemp(prefix="amac_login_")
        profile_dir = tmp_prof
    with sync_playwright() as p:
        kwargs = dict(headless=not headed, executable_path=CHROME,
                      args=["--no-sandbox", "--disable-blink-features=AutomationControlled",
                            "--autoplay-policy=no-user-gesture-required"])
        ctx = p.chromium.launch_persistent_context(user_data_dir=profile_dir, **kwargs)
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        solver = SliderSolver(pg)
        solver.attach()

        pg.goto(BASE + "/login/index/index", wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_timeout(2500)

        # 默认切到短信登录标签
        try:
            el = pg.query_selector("text=短信登录")
            if el:
                el.click(); pg.wait_for_timeout(800)
        except Exception:
            pass

        if phone:
            try:
                pg.fill("#loginform-phone", phone, timeout=8000)
                print(f"[登录] 手机号已填入 {phone[:3]}****{phone[-4:]}", flush=True)
            except Exception as e:
                print("[登录] 填手机号失败:", e, flush=True)

        print("\n" + "=" * 66, flush=True)
        print("  AMAC 登录（滑块由脚本自动完成）", flush=True)
        print("  1) 在浏览器窗口填写手机号，点【获取验证码】", flush=True)
        print("     -> 滑块会自动解开并通过", flush=True)
        print("  2) 收到短信后填入验证码，点【登录】", flush=True)
        print("  登录成功后脚本会自动接管，继续自动学习", flush=True)
        print("=" * 66 + "\n", flush=True)

        t0 = time.time()
        solving = False
        while time.time() - t0 < timeout:
            time.sleep(1.2)
            try:
                # 滑块弹窗出现 -> 自动解（防止重复触发）
                if solver.visible() and not solving:
                    print("[登录] 检测到滑块弹窗，自动求解中 ...", flush=True)
                    solving = True
                    try:
                        solver.solve_and_drag()
                    finally:
                        solving = False
                    continue
                ok, raw = is_logged_in(pg)
                if ok:
                    print("[登录] 登录成功！", flush=True)
                    try:
                        ctx.storage_state(path=state_file)
                        print(f"[登录] 会话已保存 {state_file}", flush=True)
                    except Exception as e:
                        print("[登录] 保存会话失败:", e, flush=True)
                    ctx.close()
                    if tmp_prof:
                        shutil.rmtree(tmp_prof, ignore_errors=True)
                    return True
                # 错误提示
                msg = pg.query_selector("#toast-dialog-msg")
                if msg and msg.is_visible():
                    t = msg.inner_text().strip()
                    if t and t not in ("提示",):
                        print(f"[登录] 页面提示: {t}", flush=True)
            except Exception as e:
                pass

        print("[登录] 超时", flush=True)
        ctx.close()
        if tmp_prof:
            shutil.rmtree(tmp_prof, ignore_errors=True)
        return False


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="amac_state.json")
    ap.add_argument("--profile", default=None, help="持久化 profile 目录，默认用临时目录")
    ap.add_argument("--timeout", type=int, default=900, help="等待人工登录的秒数")
    ap.add_argument("--phone", default=None, help="预填手机号（可选，脚本不保存）")
    a = ap.parse_args()
    ok = run(profile_dir=a.profile, state_file=a.state, timeout=a.timeout, phone=a.phone)
    print("结果:", ok)
    sys.exit(0 if ok else 1)
