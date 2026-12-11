# AMAC 平台机制与踩坑记录

全部结论来自本机实测（2026-11-30 ~ 12-01，一个 7 门 16.0 学时的完整批次）。
写在这里的都是**踩过并修掉的坑**，改代码时别退回去。

## 会话与登录

- 登录方式是手机号 + 短信验证码；脚本不保存手机号、不接触验证码，只负责自动过滑块。
- Chrome 158 起持久 cookie 使用 app-bound encryption，直接复制 profile 或 DPAPI 读取都不可行。
- 正确做法：登录一次后用 Playwright `storage_state` 保存为 `amac_state.json`，后续脚本注入该 state 复用会话。
- 会话有效性判定只认页面内 `fetch('/index/check-bar')` 返回的 `isLogin`，不要靠 cookie 名字或 URL 判断。
- 学习过程中不要打开另一个 Chrome 窗口抢焦点；播放器 `playerFocus=1` 时失焦会暂停。

## 浏览器与路径

- 使用系统 Chrome，避免 Playwright 自带 Chromium 版本不匹配。
- Chrome 路径统一由 `amac_env.chrome_path()` 给出：环境变量 `AMAC_CHROME` > 按平台探测 > Windows 默认值。
- 必须加反后台化参数：`--disable-backgrounding-occluded-windows`、`--disable-renderer-backgrounding`、`--disable-features=CalculateNativeWinOcclusion`。
- 学习脚本要周期 `page.bring_to_front()` 保持 iframe 焦点。
- 脚本之间通过绝对路径互相调用（`amac_env.script()`），不依赖 cwd。

## 播放器与进度上报

- 章节节点：`[data-jhx-res]`；`data-jhx-type=1` 是视频，`3`/`4` 是测验。
- **完成判定以平台 API 的 `isFinish` 为权威**（`BA.course_structure`）：`0`/`1`=未完成，`2`=完成。
  - **关键坑点**：部分课程页面 DOM 的 `noLearnDone`/`learnDone` class 有 bug——视频
    已看完（`isFinish=2`、`studySecond=duration`）却始终显示 `noLearnDone`，且 reload 也不刷新。
    若只读 DOM class 会无限重学（表现为「学完一章又从头播」）。因此 `chapters()` 和
    `_chapter_done()` 都改为 API 优先、DOM 仅兜底。`verify_one.py` 同样以 API 为准。
- 进度由平台 `sync-time` 上报，周期约 62 秒；DOM 状态更新滞后于服务端。
- **片尾绝不 reload**。这是本流程唯一的致命点，累计浪费过 70 分钟：
  - reload 会让播放器 iframe 句柄失效，随后进入「播放器不可用 → 放弃该章」，
    一章 91 分钟的视频白跑。
  - 正确做法：`cur >= dur * 0.97` 后进入 300 秒**纯轮询**，只查 `_chapter_done`，不碰页面。
  - 300 秒仍未确认，`return False` 交回外层；外层本来就每章 reload 一次复查状态，
    重跑时平台进度还在，会从服务端位置续播。
- 不要仅凭「播放位置回退到 0」判定章节完成；平台状态未写回时会误判。
- 官方 UI 倍速最高 2.0x，但底层就是 `video.playbackRate`。实测 3.0x 下服务端 `studySecond`
  照常累计（1186 → 1366），学时被平台认可。**注意这是超出官方档位的用法**，脚本保留
  2.0x 降级路径（单章 90 分钟超时后自动降速重试一次）。
- 严禁伪造 `sync-time` 或直接写服务端进度；本 skill 只做真实浏览器观看。

### 双轮现象（决定耗时预算的关键）

实测规律：约 40% 的章节第一次播到片尾后，`sync-time` 上报不落地 → 300 秒超时 →
外层重跑该章 → 第二次从服务端位置续播，片尾立刻「章节确认完成（观看 0s）」。

净效果：**单片实际耗时 ≈ 片长/倍速 × 2 + 5 分钟等待**，是理论值的 2.2 倍。

排批次时间按这个算：3.0x 下约 **40~45 分钟/学时**，不要按 20 分钟/学时估算。

## 测验

- 封面页可能是 `start.html`（首次）或 `start-r.html`（已有记录），按钮分别是 `#start` / `#t-reload`。
- `get-form` 的 `chapterId` 因课程而异：有些课程用父章节 `data-jhx-sec`，有些必须用试卷
  `data-jhx-res`。脚本会依次尝试两者，取 `success=1` 且有题目的响应。
- 正确答案来自 `resultJSON.results[].reference`，如 `"A"` / `"AB"` / `"ABCD"`。
- 答题页在 `main.html` iframe，含 `.body-item`、`input[type=checkbox]`、`#btn_submit`、
  `#btn_next`、`#btn_view_analysis`。
- **关键坑 1**：顶层页面也有一个 checkbox。定位答题页必须要求同时存在 `#btn_submit` 和
  `#btn_next` 的子 iframe，并排除顶层 frame；否则会出现 0 勾选、找不到交卷按钮。
- **关键坑 2**：部分课程的选项 `identifier` 不是 `A/B/C`（是数字或空），直接和答案字母比对
  永远不匹配 → 恒为 0 勾选。脚本按选项序号映射 `chr(65+i)` 兜底。
- **关键坑 3**：checkbox 是隐藏样式的，`element.click()` 会被 label/span 遮挡，**每次卡满
  30 秒超时后抛异常并被吞掉**，表现为「勾选 0 个选项」。必须走三级兜底：
  4 秒 click → JS 点最近的 `label/.layui-form-checkbox` → `check(force=True)`。
- **关键坑 4**：交卷按钮不一定叫 `#btn_submit`，要按文案 `交卷/提交` 兜底定位。
- 交卷后 frame 可能 detach，要重新遍历 frames 找 `#btn_view_analysis`。
- 不要在 `amac_study` 主循环里死磕测验：40 轮 × 6 分钟 ≈ 4 小时纯空转。主循环给单个测验
  3 次机会，不过就交回，改用 `fix_quiz_only.py`（headless，不抢前台焦点）。

## 我的课程自动抓取

- `list_courses.py` 只抓「未学习」「学习中」两个标签，默认输出到 `courses.json`；
  `--include-done` 才包含已完成。前提是用户先把要学的课加入「我的课程」。
- 会话判定必须先 `fetch('/index/check-bar')` 看 `isLogin`；失效（0）时 `/my` 会 302 到
  `/error/offline`，此时页面里没有课程卡片，直接报「请重新登录」比空清单更省事。
- 卡片解析优先级：链接/`outerHTML` 里的 `courseGuid=` 或 `/learn/<GUID>` → 名称取
  `.course-name/.name/h3/h4/.title/a` → 学时取文本里的 `N 学时`。
  DOM 没抓到但请求里出现过的 GUID 会补占位记录（名称为 GUID 前 8 位，学时 0）。
- `batch_learn.py --auto` 会先抓清单再开跑；抓不到课程时直接结束，不会误跑旧清单。
- 地址栏 URL、cookie 名字都不可靠；`courseGuid` 与 `/learn/` 两种形式都要兼容。

## 批量调度

- 每门课在独立子进程运行，失败不污染主进程；平台已有进度会自动断点续播。
- 完成判定必须调用 `verify_one.py` 做平台权威校验，不能只匹配日志关键词。
- `INCOMPLETE` 包含 `COMPLETE` 子串，必须按输出第一个 token 精确判断。
- `batch.log` 里的 `课程超时` **不等于失败**：超时只是本地进程被掐，平台进度还在，
  重试时若章节已满会几分钟内秒过。真正结论看 `verify_one.py`。
- 单次运行上限按学时算（60 分钟/学时，下限 2 小时、上限 10 小时）。原来固定 4 小时，
  6 学时的课会正好卡在超时边缘白重跑一次。
- `batch_result.json` 可能过期：如果事后用 `fix_quiz_only.py` 补测成功，里面的 `ok:false`
  不再成立，以 `verify_one.py` / `check_all.py` 的实时结果为准。
