---
name: amac-auto-learn
slug: amac-auto-learn
display_name: AMAC 培训自动学习
display_name_en: AMAC Training Auto-Learner
version: 1.1.0
author: 胡友来
license: MIT
category: 办公效率
tags: [amac, 基金从业, 远程培训, 学时, 自动化, playwright]
description: 自动完成中国基金业协会（AMAC）远程培训平台的待学课程——短信验证码登录、滑块自动求解、视频倍速观看、防挂机答题、单元测验自动作答、批量调度与平台状态校验。当用户要求自动学习 AMAC/基金从业人员培训课程、批量刷学时、补做单元测验，或核对课程章节完成状态与已学学时时使用。
description_zh: 自动完成中国基金业协会（AMAC）远程培训平台课程：短信登录 + 滑块求解、视频倍速观看、防挂机答题、单元测验自动作答、批量调度与平台权威校验。用于批量学完待学课程、补做测验、核对学时入账。
description_en: "Automates the AMAC (Asset Management Association of China) e-training platform: SMS-code login with slider-captcha solving, accelerated video playback, anti-idle quiz handling, auto-answered unit quizzes, batch scheduling, and authoritative progress verification against platform chapter state. Use it to finish assigned courses, retry failed quizzes, or audit per-chapter completion and credited hours."
---

# AMAC 自动学习

## 用途

在真实浏览器里完成 AMAC 培训平台的课程学习：短信验证码登录、自动过滑块、倍速观看视频、
处理防挂机弹窗、按平台返回的正确答案完成单元测验，并用平台章节状态逐课校验结果。

## 边界（先读）

- 只做**真实浏览器观看**和**平台正常答题**：不伪造 `sync-time`、不直接写服务端进度、不绕过考试逻辑。
- 平台 UI 官方倍速上限是 2.0x。脚本通过 `video.playbackRate` 设到 3.0x，实测服务端学时照常
  累计、平台认可，但这属于超出官方档位的用法，风险由使用者承担；异常时脚本会自动降回 2.0x。
- 面向**本人账号的本人课程**。不要用于替他人刷课、代考或任何违反平台服务协议的场景。
  使用者需自行确认所在机构对自动化学习的要求。

## 何时使用

- 用户要求"自动学习 AMAC 课程""把待学课程全部学完""批量刷学时"。
- 用户要求"从我的课程抓未完成的课""不用手写 GUID"——前提是课程已加入我的课程。
- 用户给出 `peixun.amac.org.cn/learn/<GUID>` 链接并要求批量处理。
- 用户要求补做单元测验，或查询课程是否通过平台校验、统计已学学时。

## 工作环境

- 所有脚本位于 `scripts/`；脚本之间用绝对路径互相调用，从哪个目录启动都可以。
- 依赖：`pip install -r requirements.txt`（playwright / Pillow / numpy）。
  首次使用还要 `playwright install chromium` 装驱动（浏览器本体仍用系统 Chrome）。
- Chrome 路径由 `AMAC_CHROME` 环境变量覆盖，未设置时自动探测 Windows / macOS / Linux 常见位置。
- 学习期间不要打开另一个 Chrome 窗口抢焦点；播放器失焦会暂停。

## 标准流程

### 1. 登录并保存会话

```bash
python amac_sms_login.py --state amac_state.json
```

脚本打开浏览器，提示用户填写手机号并点击"获取验证码"，随后自动识别并拖动滑块。
用户输入短信验证码并登录后，脚本把会话保存为 `amac_state.json`。
脚本不接触、不保存手机号和验证码。

### 2. 自动生成课程清单（推荐）

**前提：用户已经在平台把要学的课程加入「我的课程」。** 脚本只抓「未学习」+
「学习中」两个标签，已完成的不进清单；GUID、名称、学时从页面卡片解析，
DOM 抓不到时用页面请求里的 `courseGuid` 兜底。

```bash
python list_courses.py --state amac_state.json --out courses.json
# 或让批量器自己抓：python batch_learn.py --auto --state amac_state.json
```

会话失效时脚本会明确报 `isLogin=0`，先重新跑 `amac_sms_login.py`，不要拿别人的 state。
只在确实需要手工时，才复制 `assets/courses.example.json` 自行填写：

```json
[
  {"guid": "课程GUID", "name": "课程名", "hours": 1.5}
]
```

### 3. 批量学习

```bash
python batch_learn.py --courses courses.json --state amac_state.json --speed 3.0 > batch.log 2>&1
```

批量器行为：

- 每门课独立子进程运行，崩溃隔离；平台已有进度自动断点续播。
- 开课前先用 `verify_one.py` 校验，已完成的课直接跳过。
- 单次运行上限按学时算（60 分钟/学时，下限 2 小时），超时不算失败，重试会续播。
- 失败自动重试（默认 2 次），过程结果写入 `batch_result.json`。
- 完成判定只信平台校验，不信任日志关键词。

### 4. 单课学习与补测

```bash
python amac_study.py --guid <GUID> --speed 3.0 --state amac_state.json
python fix_quiz_only.py <GUID> amac_state.json
```

`fix_quiz_only.py` 是 headless 模式，只做题不播视频，不抢前台焦点，做完自动复核。

### 5. 权威校验与巡检

```bash
python verify_one.py <GUID> amac_state.json     # 单课，输出 COMPLETE (N/N)
python check_all.py --courses courses.json      # 全部课程逐章明细 + 学时汇总
```

`verify_one.py` 的输出首词是 `COMPLETE` / `INCOMPLETE`，批量器和统计都以它为准。
注意 `INCOMPLETE` 也包含 `COMPLETE` 子串，判断必须按首个 token 精确匹配。

## 脚本说明

| 脚本 | 作用 |
|---|---|
| `amac_sms_login.py` | 短信登录 + 滑块自动求解，保存 storage state |
| `solver.py` | 滑块缺口定位（梯度模板匹配），可离线标定命中率 |
| `amac_study.py` | 核心学习引擎：章节播放、倍速、防挂机、测验作答 |
| `amac_browser_api.py` | 在页面上下文调用平台自带 `MtsWebApiControll`，避免签名偏差 |
| `batch_learn.py` | 批量调度、重试、平台校验 |
| `verify_one.py` | headless 校验单课所有章节（含测验）是否完成 |
| `check_all.py` | headless 批量巡检：逐章明细 + 完成门数 + 学时汇总 |
| `list_courses.py` | 抓取个人中心课程清单和 GUID |
| `fix_quiz_only.py` | headless 补做单课测验 |
| `amac_env.py` | 跨平台常量：Chrome 路径、站点地址、脚本目录 |

## 耗时预期

实测 16.0 学时跑完用了 9 小时 45 分（≈1.83 分钟/学时 × 60，即 36 分钟/学时）。
规划批次按 **40~45 分钟/学时** 估，别按 20 分钟/学时算——原因见下方"双轮现象"。

## 故障处理

先读 `references/technical-notes.md`：平台接口、播放器机制、章节状态判定、
测验 iframe 定位、选项 identifier 差异等实测结论与已修复的坑都在那里。

常见问题：

- **视频暂停**：检查是否有其他 Chrome 窗口抢焦点；确认 `AMAC_CHROME` 指向系统 Chrome。
- **章节学完又重学**：正常现象（双轮），约 40% 的章节片尾上报不落地，第二次续播会秒过。
  **不要为了"确认"去 reload 页面**——reload 会让播放器 iframe 失效，整章白跑。
  脚本在片尾是 300 秒纯轮询，不要改成刷新。
- **测验 0 勾选**：答题页必须定位到同时含 `#btn_submit` 和 `#btn_next` 的子 iframe，
  不能选顶层页面；选项 checkbox 是隐藏样式，要点它的 label 而不是 input。
- **取不到题目**：`get-form` 的 `chapterId` 在部分课程是 `data-jhx-sec`，部分是 `data-jhx-res`；
  脚本已自动尝试两者。
- **`INCOMPLETE` 被当成成功**：必须按输出首词精确匹配 `COMPLETE`，不能用子串包含判断。
- **`batch.log` 里出现"课程超时"**：本地进程被掐，平台进度还在，重试会续播；
  以 `verify_one.py` 的结果为准，不要直接判失败。
- **`batch_result.json` 说失败但平台显示已完成**：多半是事后用 `fix_quiz_only.py` 补测成功，
  该文件已过期。以 `check_all.py` 的实时结果为准。

## 巡检纪律

批量任务运行中做进度汇报时，**只读日志**（`batch.log` 尾部 + 最新 `course_*.log`），
不要启动新的 Chrome 实例，也不要跑会打开浏览器的脚本——抢焦点会让正在播放的视频暂停。
`verify_one.py` / `check_all.py` 虽然都是 headless，也建议等批次结束再跑。
