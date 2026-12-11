"""
AMAC 自动学习引擎（重写版）

基于实地探测的页面结构：
- 章节元素: [data-jhx-res]  (data-jhx-type=1 视频, 4 测验)
- 状态类: noLearnDone(未学) / learnDone(已学) / active
- 播放器: iframe#container -> cover.html(封面) -> play.html(播放, 内含 AliPlayer)
- 倍速: 平台自带 RateComponent (isAllowSpeed=1)
- 进度: GET api-amac.ataschool.cn/sync-time, 每 60s
- 防挂机: POST api-amac.ataschool.cn/ocr/get-validate-test, 答案在响应里
"""
import json, re, time, os, sys
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from amac_env import BASE, API_ROOT as API, chrome_path, ensure_import_path

ensure_import_path()
CHROME = chrome_path()
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


class Chapter:
    def __init__(self, res_id, idx, jhx_type, name, done, sec_id=None):
        self.res_id = res_id
        self.idx = idx
        self.jhx_type = jhx_type
        self.name = name
        self.done = done
        self.sec_id = sec_id     # data-jhx-sec: 父章节 id（测验接口用）


class AmacLearner:
    def __init__(self, speed=2.0, headless=False, state_file="amac_state.json"):
        self.speed = speed
        self.headless = headless
        self.state_file = state_file
        self.pw = None
        self.browser = None
        self.ctx = None
        self.page = None
        self._validate_answer = None
        self._cur_quiz_chid = None
        self._cur_quiz_sec = None
        # 播放循环的瞬时状态，显式初始化（放在类属性上会被实例属性静默覆盖）
        self._last_pos = -1
        self._stall = 0
        self._paused_cnt = 0
        self._paused_retry = 0
        self._tail_wait = False
        self._degraded = False

    # ---------- 浏览器与登录态 ----------
    def start_browser(self):
        self.pw = sync_playwright().start()
        # 关键: 新版播放器有焦点检测 (playerFocus=1)，窗口失焦会强制 pausePlayer()。
        # 以下标志保证窗口不被系统判定为"后台/遮挡"，从而可以持续播放。
        self.browser = self.pw.chromium.launch(
            headless=self.headless, executable_path=CHROME,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled",
                  "--autoplay-policy=no-user-gesture-required", "--mute-audio",
                  "--disable-backgrounding-occluded-windows",
                  "--disable-renderer-backgrounding",
                  "--disable-background-timer-throttling",
                  "--disable-features=CalculateNativeWinOcclusion",
                  "--disable-ipc-flooding-protection",
                  "--disable-features=IntensiveWakeUpThrottling"])
        self.ctx = self.browser.new_context(viewport={"width": 1600, "height": 950},
                                            locale="zh-CN", user_agent=UA)
        try:
            state = json.load(open(self.state_file, encoding="utf-8"))
            self.ctx.add_cookies(state["cookies"])
            log(f"已注入会话 cookie ({len(state['cookies'])} 个)")
        except Exception as e:
            log("会话注入失败:", e)
        log("浏览器已启动")

    def is_logged_in(self):
        try:
            pg = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
            if "peixun.amac.org.cn" not in (pg.url or ""):
                pg.goto(BASE + "/", wait_until="domcontentloaded", timeout=60000)
                pg.wait_for_timeout(2000)
            j = pg.evaluate("""async () => {
                const r = await fetch('/index/check-bar', {credentials:'include'});
                return await r.text();
            }""")
            c = str(j).replace(" ", "")
            log("check-bar:", str(j)[:130])
            return '"isLogin":1' in c or '"isLogin":true' in c
        except Exception as e:
            log("登录态检查异常:", e)
            return False

    def require_login(self):
        if self.is_logged_in():
            log("会话有效")
            return True
        log("会话无效，需要重新登录")
        return False

    # ---------- 章节管理 ----------
    _finish_map_cache = None
    _finish_map_ts = 0

    def _api_finish_map(self, force=False):
        """从平台 API 读取章节完成状态 {res_id: isFinish}，权威来源。

        实测某些课程页面 DOM 的 learnDone/noLearnDone 有滞后 bug：
        视频已 isFinish=2（studySecond 达标）但 DOM 仍是 noLearnDone，
        且 reload 也不更新。此时必须以 API 的 isFinish 为准，否则会无限重学。
        """
        now = time.time()
        if (not force and self._finish_map_cache is not None
                and now - self._finish_map_ts < 15):
            return self._finish_map_cache
        result = {}
        try:
            import amac_browser_api as BA
            info = self.page.evaluate("""() => {
                const m = window.mtsControll || {};
                const i = m._initInfo || {};
                return {sid: i.studentId, guid: i.courseGuid};
            }""")
            guid = info.get("guid") or ""
            if not guid:
                mm = re.search(r"/learn/([0-9A-Fa-f-]{36})", self.page.url or "")
                guid = mm.group(1) if mm else ""
            sid = info.get("sid")
            if sid and guid:
                chs, _ = BA.course_structure(self.page, guid, sid)
                for c in chs:
                    # isFinish: 0/1=未完成, 2=完成（平台实测口径）
                    result[str(c["id"])] = int(c.get("isFinish") or 0) >= 2
        except Exception as e:
            log("  [api] 读取章节状态失败:", e)
        self._finish_map_cache = result
        self._finish_map_ts = now
        return result

    def chapters(self):
        """读取当前课程的所有章节（完成状态以平台 API isFinish 为准）"""
        out = []
        try:
            els = self.page.query_selector_all("[data-jhx-res]")
        except Exception:
            return out
        finish_map = self._api_finish_map(force=True)
        for el in els:
            try:
                res = el.get_attribute("data-jhx-res")
                idx = el.get_attribute("data-idx") or "0"
                jt = el.get_attribute("data-jhx-type") or "1"
                sec = el.get_attribute("data-jhx-sec")
                cls = el.get_attribute("class") or ""
                name = (el.inner_text() or "").strip().replace("\n", " ")[:40]
                # 平台 API 优先（权威），DOM class 兜底
                if str(res) in finish_map:
                    done = finish_map[str(res)]
                elif "noLearnDone" in cls:
                    done = False
                elif "learnDone" in cls:
                    done = True
                else:
                    done = False
                out.append(Chapter(res, int(idx), jt, name, done, sec))
            except Exception:
                pass
        return out

    def click_chapter(self, ch):
        """点击章节节点

        播放器 iframe 会盖住章节列表，常规 click 会被 pointer-events 拦截并
        白等 30 秒。这里走 _click_el 的三级兜底（4s click -> JS 点 -> check force）。
        """
        try:
            el = self.page.query_selector(f'[data-jhx-res="{ch.res_id}"]')
            if not el:
                return False
            try:
                el.scroll_into_view_if_needed(timeout=2000)
            except Exception:
                pass
            ok = self._click_el(el)
            self.page.wait_for_timeout(3500)
            if not ok:
                log("  章节点击未生效（已在 JS 层尝试）")
            return True
        except Exception as e:
            log("点击章节失败:", e)
            return False

    # ---------- 学习主流程 ----------
    def study_course(self, guid, course_id=None, quiz_only=False):
        """驱动一门课直到所有章节完成

        quiz_only=True 时跳过未完成的视频章节，只做题（补测用）。
        """
        url = f"{BASE}/learn/{guid}"
        log(f"打开课程页 {url}")
        if self.page is None or self.page.is_closed():
            self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.goto(url, wait_until="domcontentloaded", timeout=90000)
        self.page.wait_for_timeout(4500)

        # 拦截防挂机检测响应（缓存服务端下发的正确答案）
        self._validate_answer = None

        def on_response(resp):
            if "get-validate-test" in (resp.url or ""):
                try:
                    data = resp.json()
                    info = data.get("data") or {}
                    item = info.get("itemInfo") if isinstance(info.get("itemInfo"), dict) else info
                    if isinstance(item, dict) and item.get("subject"):
                        self._validate_answer = item
                        log("  [防挂机] 捕获题目:", str(item.get("subject"))[:36])
                except Exception:
                    pass
        self.page.on("response", on_response)

        # 若未加入学习则加入
        body = self.page.inner_text("body")
        if "加入学习" in body and "已学" not in body.split("加入学习")[0][-200:]:
            if course_id:
                log("加入学习 ...")
                self.page.evaluate(
                    """async (cid) => {
                        const fd = new URLSearchParams();
                        fd.set('courseId', cid); fd.set('addressId','');
                        const r = await fetch('/order/api/free-order', {method:'POST', credentials:'include',
                            headers:{'Content-Type':'application/x-www-form-urlencoded'}, body: fd.toString()});
                        return await r.text();
                    }""", course_id)
                self.page.wait_for_timeout(3000)
                self.page.reload(wait_until="domcontentloaded")
                self.page.wait_for_timeout(4000)

        chs = self.chapters()
        log(f"共 {len(chs)} 个章节:")
        for c in chs:
            log(f"   - {c.name} (res={c.res_id}, type={c.jhx_type}, 已学={c.done})")

        # 循环驱动：每轮取当前未完成的章节学习，完成后刷新列表
        # （平台播完会自动跳下一章，这里以状态为准反复推进）
        # 测验节点类型: data-jhx-type = 3 (单元测验) / 4 (章测验)
        # 轮次上限按章节数放大：双轮现象下每章平均要跑 2 次
        max_rounds = max(40, len(chs) * 4)
        quiz_tries = {}          # 单个测验最多尝试 3 次，避免 40 轮空转
        for round_ in range(max_rounds):
            chs = self.chapters()
            pending = [c for c in chs if not c.done and c.jhx_type == "1"]
            quizzes = [c for c in chs if not c.done and c.jhx_type in ("3", "4")]
            if quiz_only and pending:
                log(f"  跳过 {len(pending)} 个未完成视频章节（quiz_only 模式）")
                pending = []
            log(f"\n--- 第 {round_+1} 轮: 剩余未学 {len(pending)} 章, 测验 {len(quizzes)} 个 ---")

            if not pending and not quizzes:
                log("全部章节与测验均已完成")
                break

            if pending:
                ch = pending[0]
                log(f"=== 学习: {ch.name} ===")
                self.click_chapter(ch)
                self._play_chapter(ch)
                # 平台状态上报有延迟(sync-time 周期 62s)，刷新页面同步 DOM 状态
                time.sleep(3)
                try:
                    self.page.reload(wait_until="domcontentloaded", timeout=60000)
                    self.page.wait_for_timeout(4000)
                except Exception as e:
                    log("  刷新失败:", e)
                continue

            # 只剩测验
            attempted = False
            for q in quizzes:
                n = quiz_tries.get(q.res_id, 0)
                if n >= 3:
                    continue
                quiz_tries[q.res_id] = n + 1
                attempted = True
                log(f"=== 测验: {q.name} (第 {n+1} 次) ===")
                self._cur_quiz_chid = q.res_id
                self._cur_quiz_sec = q.sec_id
                self.click_chapter(q)
                self._handle_quiz()
            if not attempted:
                left = ", ".join(q.name for q in quizzes)
                log(f"未完成测验已重试 3 次仍未通过: {left}")
                log("建议单独运行 fix_quiz_only.py 补测（headless，不干扰前台）")
                break
            time.sleep(2)

        # 最终复查
        log("\n=== 最终章节状态 ===")
        for c in self.chapters():
            log(f"   {c.name}: 已学={c.done}")

    def _play_chapter(self, ch):
        """播放单个章节直到完成

        完成判定（任一成立）：
        1) 章节 DOM 状态变为 learnDone
        2) 视频 ended
        3) 播放位置回退到 0（平台播完重置播放器）且此前已接近片尾
        """
        # 等播放器 iframe 切换到 play.html
        frame = None
        for _ in range(30):
            frame = self._player_frame()
            if frame is not None:
                break
            time.sleep(1)
        if frame is None:
            log("  播放器未就绪，尝试点击播放按钮")
            self._click_play_button()
            time.sleep(3)
            frame = self._player_frame()
            if frame is None:
                log("  找不到播放器，跳过该章")
                return False

        ok = self._set_speed(frame)
        log(f"  倍速 {self.speed}x: {'已设置' if ok else '设置失败'}")

        # 播放器需要时间准备（取流、缓冲），先等待其真正开始播放
        started = False
        for _ in range(40):
            self._play(frame)
            self._keep_focus()
            time.sleep(2)
            st0 = self._player_status(frame)
            if st0.get("current", 0) > 0.5 or st0.get("status") == "playing":
                started = True
                break
        if not started:
            log("  播放器未能启动，继续尝试")
        log("  播放器已就绪")

        t0 = time.time()
        last_log = 0
        max_pos = 0.0
        self._paused_cnt = 0
        self._paused_retry = 0
        self._stall = 0
        # 每章必须重置片尾等待标记，否则后续章节不会进入片尾确认
        self._tail_wait = False

        err_count = 0
        while time.time() - t0 < 5400:  # 单章最长 90 分钟
            time.sleep(3)
            st = self._player_status(frame)
            self._handle_anti_hanging()

            # 播放器不可用（err/novideo）连续多次 -> 快速失败，避免空转
            if st.get("status") in ("err", "novideo") or st.get("current", 0) < 0:
                err_count += 1
                if err_count >= 10:
                    log("  播放器不可用，放弃该章")
                    return False
            else:
                err_count = 0

            # 周期性保持窗口聚焦（防止播放器因失焦暂停）
            if int(time.time() - t0) % 20 < 3:
                self._keep_focus()

            # 1) 章节已完成（DOM 状态）
            if self._chapter_done(ch):
                log(f"  章节标记为已完成 (观看 {int(max_pos)}s)")
                return True

            # 2) 视频自然结束
            if st.get("ended"):
                log(f"  播放结束 (观看 {int(st.get('current',0))}s)")
                return True

            cur = float(st.get("current", 0) or 0)
            dur = float(st.get("duration", 0) or 0)

            # 1.5) 播放接近片尾 -> 等待上报后刷新页面确认状态
            if dur > 0 and cur >= dur * 0.97 and max_pos > 0 and not getattr(self, "_tail_wait", False):
                self._tail_wait = True
                log("  已到片尾，等待平台上报状态（sync-time 周期约 62 秒）...")
                tail_t0 = time.time()
                last_tail_log = 0
                tail_cur = cur
                # 纯轮询，禁止 reload：reload 会让播放器 iframe 句柄失效，
                # 实测触发「播放器不可用 -> 放弃该章」，整章视频白跑（最长 91 分钟）。
                # 平台在 sync-time 上报后由页面自行刷新章节状态，轮询 _chapter_done 即可。
                while time.time() - tail_t0 < 300:
                    time.sleep(5)
                    tail_st = self._player_status(frame)
                    tail_cur = float(tail_st.get("current", 0) or 0)
                    if self._chapter_done(ch):
                        log(f"  章节确认完成 (观看 {int(tail_cur)}s)")
                        return True
                    elapsed = time.time() - tail_t0
                    if elapsed - last_tail_log > 30:
                        last_tail_log = elapsed
                        log(f"  片尾等待中 {int(elapsed)}s（当前 {int(tail_cur)}/{int(dur)}s）")
                # 超时：把决定权交回外层（外层 reload 后按平台章节状态决定是否重跑该章）
                self._tail_wait = False
                log("  片尾上报超时，交回外层复查章节状态（未 reload，保留播放器）")
                return False

            if cur > max_pos:
                max_pos = cur

            now = time.time()
            if now - last_log > 30:
                last_log = now
                log(f"  进度 {int(cur)}/{int(dur)}s status={st.get('status')}")

            if st.get("status") == "paused":
                # 播放器缓冲中会短暂 paused，连续多次才判定为真暂停
                self._paused_cnt += 1
                if self._paused_cnt >= 3:
                    foc = self._focus_state(frame)
                    log(f"  持续暂停，重新播放 (focus={foc})")
                    self._keep_focus()
                    self._play(frame)
                    self._paused_cnt = 0
                    # 仍暂停 -> seek 重置缓冲
                    if self._paused_retry < 3:
                        self._paused_retry += 1
                        time.sleep(1)
                        st2 = self._player_status(frame)
                        if st2.get("status") == "paused":
                            log(f"  仍暂停，seek 重置 (pos={int(st2.get('current',0))})")
                            self._seek_recover(frame)
            else:
                self._paused_cnt = 0
                self._paused_retry = 0

            # 播放位置长时间不动 -> 重新触发
            if int(cur) == int(self._last_pos) and cur > 0:
                self._stall += 1
                if self._stall > 30:
                    log("  播放卡住，重新触发播放")
                    self._play(frame)
                    self._stall = 0
            else:
                self._stall = 0
            self._last_pos = cur

        log("  章节超时")
        # 降级倍速重试一次
        if self.speed > 2.0 and not getattr(self, "_degraded", False):
            self._degraded = True
            self.speed = 2.0
            log(f"  倍速降级到 {self.speed}x 重试本章")
            self.click_chapter(ch)
            return self._play_chapter(ch)
        return False

    def _chapter_done(self, ch):
        """检查章节是否完成：平台 API isFinish 优先，DOM class 兜底"""
        fm = self._api_finish_map()
        if str(ch.res_id) in fm:
            return fm[str(ch.res_id)]
        try:
            el = self.page.query_selector(f'[data-jhx-res="{ch.res_id}"]')
            if not el:
                return False
            cls = el.get_attribute("class") or ""
            return "learnDone" in cls and "noLearnDone" not in cls
        except Exception:
            return False

    def _keep_focus(self):
        """把窗口置前，确保 iframe 的 document.hasFocus() 为 true"""
        try:
            self.page.bring_to_front()
        except Exception:
            pass

    def _focus_state(self, frame):
        """读取 iframe / 父页面的焦点状态"""
        try:
            return frame.evaluate("""() => {
                let pf = 'n/a';
                try { pf = document.parent.hasFocus(); } catch(e) {}
                return `iframe=${document.hasFocus()} parent=${pf} vis=${document.visibilityState}`;
            }""")
        except Exception as e:
            return f"err:{e}"

    def _seek_recover(self, frame):
        """播放卡死时：微退 seek 触发重新缓冲"""
        try:
            frame.evaluate("""() => {
                const v = document.querySelector('video');
                if (!v) return;
                const t = Math.max(0, (v.currentTime||0) - 1);
                try { v.currentTime = t; } catch(e) {}
                v.muted = true;
                v.play().catch(()=>{});
            }""")
        except Exception as e:
            log("  seek 恢复异常:", e)

    def _click_play_button(self):
        for kw in ["开始学习", "继续学习", "播放", "学习"]:
            try:
                el = self.page.query_selector(f"text={kw}")
                if el and el.is_visible():
                    el.click(); log(f"  点击了「{kw}」"); return True
            except Exception:
                pass
        return False

    def _player_frame(self):
        """找到含 video 元素的 iframe"""
        best = None
        for fr in self.page.frames:
            try:
                if fr.query_selector("video"):
                    best = fr
                    if "play" in (fr.url or ""):
                        return fr
            except Exception:
                pass
        return best

    def _set_speed(self, frame):
        """设置播放倍速

        平台 UI 官方档位最高 2.0x（RateComponent: 0.5/1.0/1.25/1.5/2.0），
        但底层 setSpeed 就是设 video.playbackRate。实测 3.0x 下服务端
        studySecond 照常累计（1186 -> 1366），平台认可。
        """
        try:
            r = frame.evaluate(
                """(sp) => {
                    const v = document.querySelector('video');
                    const p = window.MtsWebAliPlayer && window.MtsWebAliPlayer.player;
                    let ok = false;
                    if (p) {
                        try { p.setSpeed(sp); ok = true; } catch(e) {}
                        try { p.setRate(sp); ok = true; } catch(e) {}
                    }
                    if (v) {
                        try { v.playbackRate = sp; v.defaultPlaybackRate = sp; ok = true; } catch(e) {}
                    }
                    return {ok: ok, rate: v ? v.playbackRate : null};
                }""", self.speed)
            if isinstance(r, dict):
                rate = r.get("rate")
                if r.get("ok") and rate is not None and abs(float(rate) - self.speed) < 0.01:
                    return True
                # 生效值不符 -> 强制重设
                frame.evaluate("(sp)=>{const v=document.querySelector('video'); if(v){v.playbackRate=sp; v.defaultPlaybackRate=sp;}}", self.speed)
                time.sleep(0.5)
                r2 = frame.evaluate("()=>{const v=document.querySelector('video'); return v?v.playbackRate:null;}")
                return r2 is not None and abs(float(r2) - self.speed) < 0.01
            return bool(r)
        except Exception as e:
            log("  设置倍速异常:", e); return False

    def _play(self, frame, restart=False):
        try:
            frame.evaluate("""(rst) => {
                const p = window.MtsWebAliPlayer && window.MtsWebAliPlayer.player;
                const v = document.querySelector('video');
                if (v) {
                    v.muted = true;
                    if (rst) { try { v.currentTime = 0; } catch(e) {} }
                    v.play().catch(()=>{});
                }
                if (p) { try { p.play(); } catch(e) {} }
                const btn = document.querySelector('.prism-big-play-btn');
                if (btn && btn.offsetParent !== null) { try { btn.click(); } catch(e) {} }
            }""", restart)
        except Exception as e:
            log("  播放异常:", e)

    def _player_status(self, frame):
        try:
            return frame.evaluate("""() => {
                const v = document.querySelector('video');
                if (!v) return {current:-1, duration:0, status:'novideo', ended:false};
                return {current: v.currentTime||0, duration: v.duration||0,
                        status: v.paused ? 'paused' : (v.ended ? 'ended' : 'playing'),
                        ended: !!v.ended};
            }""")
        except Exception:
            return {"current": -1, "duration": 0, "status": "err", "ended": False}

    # ---------- 防挂机弹窗 ----------
    MODAL_SEL = (".layer-authentication-modal, #vip_limit_wrap, "
                 ".interactive-stop-study-alert")

    def _click_text_in(self, root, text):
        """在 root 子树内按文本点选项

        只认语义化的选项元素（label/li/layui 单选），不遍历 div ——
        否则会命中包住所有选项的容器 div，点出一个随机答案。
        """
        if not text:
            return False
        try:
            els = root.query_selector_all("label, li, .layui-form-radio, .option, .answer-item")
        except Exception:
            return False
        for el in els:
            try:
                t = (el.inner_text() or "").strip()
            except Exception:
                continue
            if text in t and len(t) < 150:
                if self._click_el(el):
                    return True
        return False

    def _handle_anti_hanging(self):
        try:
            modal = self.page.query_selector(self.MODAL_SEL)
        except Exception:
            return
        if not modal:
            return

        ans = self._validate_answer
        if not ans:
            log("  [防挂机] 检测到弹窗（无答案缓存），尝试直接确认")
            self._click_confirm()
            return

        opts = ans.get("options") or {}
        try:
            ans_idx = int(ans.get("answer"))
        except Exception:
            ans_idx = 0
        keys = list(opts.keys()) if isinstance(opts, dict) else [str(i) for i in range(len(opts))]
        target_text = None
        if isinstance(opts, dict) and 0 <= ans_idx < len(keys):
            target_text = opts.get(keys[ans_idx])
        log(f"  [防挂机] 作答: {str(ans.get('subject'))[:30]} -> "
            f"idx={ans_idx} text={str(target_text)[:24]}")

        clicked = False
        # 1) 只在弹窗子树内找（最安全）
        if target_text:
            clicked = self._click_text_in(modal, str(target_text).strip())
        # 2) 弹窗可能在 iframe 里，逐个 frame 找弹窗再匹配
        if not clicked and target_text:
            for fr in list(self.page.frames):
                try:
                    hit = fr.query_selector(self.MODAL_SEL)
                except Exception:
                    continue
                if hit and self._click_text_in(hit, str(target_text).strip()):
                    clicked = True
                    break
        # 3) 文本匹配不到，按序号兜底
        if not clicked:
            try:
                els = self.page.query_selector_all(
                    ".layui-form-radio, .layui-radio, input[type=radio]")
                if len(els) > ans_idx:
                    self._click_el(els[ans_idx])
                    clicked = True
            except Exception:
                pass
        log(f"  [防挂机] 选项点击{'成功' if clicked else '失败'}")
        time.sleep(0.6)
        self._click_confirm()
        self._validate_answer = None

    def _click_confirm(self):
        for sel in [".layui-layer-btn0", "#vip_limit_wrap .btn-primary",
                    ".interactive-stop-study-alert .btn", ".layer-authentication-modal .btn-primary",
                    ".btn-primary"]:
            try:
                b = self.page.query_selector(sel)
                if b and b.is_visible():
                    b.click(); return True
            except Exception:
                pass
        return False

    # ---------- 章测验 ----------
    def _handle_quiz(self):
        """章测验自动作答

        流程: start.html(封面, #start 开始答题) -> main.html(答题页)
              -> 逐题勾选 -> #btn_submit 交卷
        """
        time.sleep(2)

        # 1) 取题目与正确答案
        api_items = []
        try:
            import amac_browser_api as BA
            init = self.page.evaluate("""() => {
                const m = window.mtsControll; if (!m) return null;
                const i = m._initInfo || {};
                return {studentId: i.studentId, studentCourseId: i.studentCourseId,
                        courseGuid: i.courseGuid};
            }""")
            # 不同课程的 get-form chapterId 可能是父章节 sec，也可能是试卷 res，
            # 两个都试，取能返回题目的那个。
            chids = [x for x in [getattr(self, "_cur_quiz_sec", None),
                                 getattr(self, "_cur_quiz_chid", None)] if x]
            if init and init.get("studentId") and chids:
                for chid in chids:
                    r = BA.quiz_form(self.page, init["courseGuid"], init["studentId"],
                                     chid, scid=init.get("studentCourseId") or 0)
                    if r.get("success") == 1:
                        api_items = self._parse_items(r.get("data"))
                        if api_items:
                            log(f"  [测验] API 取到 {len(api_items)} 题 (chapterId={chid}), 答案: "
                                f"{[i.get('answer') for i in api_items]}")
                            break
                if not api_items:
                    log("  [测验] 未能从 API 取得题目，将盲选作答")
        except Exception as e:
            log("  [测验] API 取题异常:", e)

        # 2) 封面帧可能是 start.html(首次) 或 start-r.html(已有记录->成绩页)
        #    分别对应按钮: #start(开始答题) / #t-reload(重新答题) / #analysis(查看解析)
        start_fr = None
        for fr in self.page.frames:
            if "/start" in (fr.url or ""):
                start_fr = fr; break
        if start_fr:
            for sel in ["#t-reload", "#start"]:
                try:
                    btn = start_fr.query_selector(sel)
                    if btn and btn.is_visible():
                        label = (btn.inner_text() or "").strip()
                        log(f"  点击「{label}」({sel})")
                        btn.click()
                        self.page.wait_for_timeout(6000)
                        break
                except Exception as e:
                    log(f"  点击 {sel} 异常:", e)

        # 3) 定位答题页：必须是同时含「交卷」和「下一题」的 iframe。
        #    顶层页面也有一个 checkbox，仅凭 checkbox 会误选顶层页。
        answer_fr = None
        for _ in range(25):
            # 优先找含完整答题控件的 iframe
            for fr in self.page.frames:
                if fr == self.page.main_frame:
                    continue
                try:
                    if fr.query_selector("#btn_submit") and fr.query_selector("#btn_next"):
                        answer_fr = fr; break
                except Exception:
                    continue
            if answer_fr:
                break
            # 退而求其次：只要有交卷按钮的子帧
            for fr in self.page.frames:
                if fr == self.page.main_frame:
                    continue
                try:
                    if fr.query_selector("#btn_submit"):
                        answer_fr = fr; break
                except Exception:
                    continue
            if answer_fr:
                break
            time.sleep(1)
        if answer_fr:
            log(f"  答题页 frame: {answer_fr.url[:80]}")
        if answer_fr is None:
            log("  未找到答题页，当前 frames:")
            for i, fr in enumerate(self.page.frames):
                try:
                    has = fr.query_selector("#btn_submit, input[type=checkbox], .body-item")
                    log(f"    [{i}] {fr.url[:80]} has_answer={bool(has)}")
                except Exception as e:
                    log(f"    [{i}] {fr.url[:80]} err={e}")
            return False
        log("  进入答题页")

        # 4) 逐题作答
        total = len(api_items)
        idx = 0
        while idx < max(total, 1) + 3:
            n = self._answer_one(answer_fr, api_items[idx] if idx < len(api_items) else None)
            log(f"    第 {idx+1} 题: 勾选 {n} 个选项")
            idx += 1
            # 下一题
            nxt = answer_fr.query_selector("#btn_next")
            if nxt:
                try:
                    disabled = nxt.get_attribute("disabled") is not None
                    cls = nxt.get_attribute("class") or ""
                    if disabled or "btn-gray" in cls:
                        break
                    nxt.click()
                    answer_fr.wait_for_timeout(900)
                    continue
                except Exception:
                    break
            else:
                break

        # 5) 交卷
        time.sleep(1)
        try:
            submit = answer_fr.query_selector("#btn_submit")
            if submit is None:
                # 兜底：该课答题页无 #btn_submit，按文案定位
                for sel in ["button:has-text('交卷')", "a:has-text('交卷')",
                            "button:has-text('提交')", "a:has-text('提交')",
                            ".btn-submit", "input[type=submit]"]:
                    try:
                        submit = answer_fr.query_selector(sel)
                        if submit:
                            log(f"  交卷按钮兜底命中: {sel}")
                            break
                    except Exception:
                        continue
        except Exception:
            submit = None
        if submit:
            try:
                log("  点击「交卷」")
                submit.click()
            except Exception as e:
                log("  交卷点击异常:", e)
            try:
                self.page.wait_for_timeout(2500)
                self._confirm_submit()
                self.page.wait_for_timeout(3500)
            except Exception as e:
                log("  确认交卷异常:", e)
            # frame 可能已 detach，重新查找并点「作答完成」
            try:
                for fr in self.page.frames:
                    va = fr.query_selector("#btn_view_analysis")
                    if va:
                        log("  点击「作答完成」")
                        va.click()
                        self.page.wait_for_timeout(2500)
                        break
            except Exception as e:
                log("  作答完成异常:", e)
            log("  测验提交完成")
            return True
        else:
            log("  未找到交卷按钮")
        return False

    def _confirm_submit(self):
        """处理交卷确认弹窗"""
        for sel in [".layui-layer-btn0", "#d_sub_confirm", ".btn-primary"]:
            try:
                b = self.page.query_selector(sel)
                if b and b.is_visible():
                    b.click(); return True
            except Exception:
                pass
        for fr in self.page.frames:
            try:
                b = fr.query_selector(".layui-layer-btn0, #d_sub_confirm")
                if b and b.is_visible():
                    b.click(); return True
            except Exception:
                pass
        return False

    @staticmethod
    def _click_el(el):
        """尽力点击：常规 click 对隐藏样式 checkbox 会等 30s 超时，
        退化为 JS 点击其 label/样式容器（layui 的可见点击目标是 span）"""
        try:
            el.click(timeout=4000)
            return True
        except Exception:
            pass
        try:
            ok = el.evaluate(
                """e => {
                    const box = e.closest('label, .layui-form-checkbox, .layui-form-radio')
                              || e.parentElement;
                    if (box) { box.click(); return true; }
                    e.click(); return true;
                }"""
            )
            return bool(ok)
        except Exception:
            pass
        try:
            el.check(force=True, timeout=2500)
            return True
        except Exception:
            return False

    def _answer_one(self, frame, item):
        """在当前题上勾选选项；有 item 则按正确答案精确勾选"""
        n = 0
        try:
            # 定位当前题容器
            body = frame.query_selector(".body-item")
            if body is None:
                body = frame
            # 选项 checkbox
            boxes = body.query_selector_all("input[type=checkbox], input[type=radio]")
            if not boxes:
                return 0
            want = set((item.get("answer") or "").strip().upper()) if item else None
            opts = (item or {}).get("options") or []
            for i, b in enumerate(boxes):
                try:
                    oid = str(opts[i].get("id") or "").strip().upper() if i < len(opts) else ""
                    # 该课选项 identifier 非 A/B/C（多为数字或空），按选项顺序映射为 A/B/C...
                    if len(oid) != 1 or not oid.isalpha():
                        oid = chr(65 + i)
                    if want is None:
                        if self._click_el(b):
                            n += 1
                    elif oid in want:
                        if self._click_el(b):
                            n += 1
                except Exception:
                    continue
            # 多选题全不选的情况
            if n == 0 and want:
                log(f"      未能匹配选项 (答案={want}, 选项ID={[str(o.get('id')) for o in opts]})，退化选第一项")
                try:
                    if self._click_el(boxes[0]):
                        n = 1
                except Exception:
                    pass
        except Exception as e:
            log("    作答异常:", e)
        return n

    def _parse_items(self, data):
        """从 get-form 返回中提取题目与正确答案

        结构:
          itemJSON.items[].item.questions[].question.text / .options[]
          resultJSON.results[].reference  -> 正确答案 identifier（如 "A" / "ABCD"）
        """
        items = []
        if not data:
            return items
        if isinstance(data, dict):
            ij = data.get("itemJSON") or {}
            rj = data.get("resultJSON") or {}
        else:
            return items

        # 题目 -> (itemId, questionId) 的正确答案
        answers = {}
        for res in (rj.get("results") or []):
            try:
                ref = res.get("reference")
                if isinstance(ref, list):
                    ref = "".join(str(x) for x in ref)
                if ref is None:
                    continue
                answers[(res.get("itemId"), str(res.get("quesId")))] = str(ref)
            except Exception:
                pass

        for it in (ij.get("items") or []):
            try:
                item_id = it.get("id")
                inner = it.get("item") or {}
                for q in (inner.get("questions") or []):
                    qid = str(q.get("id"))
                    question = q.get("question") or {}
                    text = question.get("text") or ""
                    opts = []
                    for o in (question.get("options") or []):
                        opts.append({"id": o.get("identifier"), "text": o.get("text")})
                    ans = answers.get((item_id, qid))
                    if ans is None:
                        # 兜底：按顺序匹配
                        for res in (rj.get("results") or []):
                            if res.get("itemId") == item_id:
                                r = res.get("reference")
                                ans = "".join(str(x) for x in r) if isinstance(r, list) else str(r or "")
                                break
                    items.append({"question": text, "options": opts, "answer": ans,
                                  "type": inner.get("type")})
            except Exception:
                continue
        return items


    def close(self):
        try:
            if self.ctx: self.ctx.close()
            if self.browser: self.browser.close()
            if self.pw: self.pw.stop()
        except Exception:
            pass


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--guid", required=True)
    ap.add_argument("--course-id", default=None)
    ap.add_argument("--speed", type=float, default=2.0)
    ap.add_argument("--state", default="amac_state.json")
    ap.add_argument("--quiz-only", action="store_true", help="跳过视频，只补做测验")
    ap.add_argument("--headless", action="store_true", help="无头模式（不抢前台焦点）")
    a = ap.parse_args()

    L = AmacLearner(speed=a.speed, headless=a.headless, state_file=a.state)
    try:
        L.start_browser()
        if L.require_login():
            L.study_course(a.guid, a.course_id, quiz_only=a.quiz_only)
        else:
            log("请先运行 amac_sms_login.py 完成登录")
    except KeyboardInterrupt:
        log("用户中断")
    except Exception as e:
        log(f"异常: {e}")
        import traceback; traceback.print_exc()
    finally:
        L.close()
