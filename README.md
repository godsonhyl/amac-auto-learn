# AMAC 培训自动学习 [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE.txt) [![Version](https://img.shields.io/badge/version-1.1.0-blue.svg)](SKILL.md)

自动完成中国基金业协会（AMAC）远程培训平台的待学课程：短信验证码登录、滑块自动求解、视频倍速观看、
防挂机答题、单元测验自动作答，以及**以平台章节状态为准**的完成度校验。

> 面向本人账号的本人课程。只做真实浏览器观看与平台正常答题，不伪造进度、不绕过考试逻辑。
> 平台 UI 官方倍速上限 2.0x，脚本默认 3.0x 属超出官方档位的用法，风险自负。

## 能力一览

| 模块 | 能力 | 是否变更平台状态 |
| --- | --- | --- |
| 登录与会话 | 短信验证码登录 + 滑块求解，会话保存到本地 | 是（登录） |
| 课程清单 | 从「我的课程」抓「未学习」「学习中」的 GUID / 名称 / 学时 | 否（只读） |
| 批量学习 | 逐课子进程隔离、失败重试、断点续播、防挂机答题 | 是 |
| 单元测验 | 按平台返回答案自动勾选交卷，支持单课补测 | 是 |
| 完成度校验 | 以平台 API 的 `isFinish` 权威判定（DOM class 有滞后 bug），不信日志关键词 | 否（只读） |

## 环境要求

| 要求 | 说明 |
| --- | --- |
| **Windows** | 已验证；macOS / Linux 有路径探测但未实测 |
| **系统 Chrome** | 自动探测；探测不到时用 `AMAC_CHROME` 环境变量指定 |
| **Python 3** | 安装 `requirements.txt`（Playwright）；已验证 3.13 / 3.14 |
| **AMAC 账号** | 本人账号，能接收短信验证码 |
| **WorkBuddy 桌面端** | 仅在对话中触发技能时需要；直接跑脚本不依赖 |

## 安装

仓库当前公开；open.workbuddy 版本因基础安全检测驳回，尚未上架，只能从 GitHub 获取。

### 方式一：克隆仓库（推荐）

在技能目录的父目录下执行：

```bash
git clone https://github.com/godsonhyl/amac-auto-learn.git ~/.workbuddy/skills/amac-auto-learn
cd ~/.workbuddy/skills/amac-auto-learn
pip install -r requirements.txt
playwright install chromium
```

Windows CMD 中把 `~/.workbuddy` 换成 `%USERPROFILE%\.workbuddy`。装完刷新或重启 WorkBuddy，
技能列表里应出现「AMAC 培训自动学习」。

### 方式二：下载源码压缩包

从 GitHub 下载仓库 zip 并解压，把 `amac-auto-learn` 目录放到 `~/.workbuddy/skills/` 下，
再执行上面的 `pip install` 与 `playwright install`。两种方式安装后的目录结构一致：
`scripts/`、`references/`、`assets/` 与 `SKILL.md` 同级。

> **兼容性说明**：本技能仅在 WorkBuddy 中完成验证。若在其他 Agent 中使用，遇到脚本或流程问题，
> 请直接让该 Agent 结合报错信息与 `references/technical-notes.md` 自行排查解决。

## 使用

**前提**：先把要学的课程加入平台「我的课程」；自动抓取只认其中的「未学习」「学习中」。

流程：本人登录 → 自动抓取未完成课程 → 批量学习 → 平台权威校验。

在技能目录下执行（Windows CMD 用反斜杠路径，PowerShell / Git Bash 用正斜杠）：

```bash
# 1) 登录（弹出浏览器，本人填手机号 + 验证码，滑块脚本自动过）
python scripts/amac_sms_login.py --state amac_state.json

# 2) 批量学习（--auto 自动抓未完成课程并写入 courses.json）
python scripts/batch_learn.py --auto --state amac_state.json --speed 3.0 > batch.log 2>&1

# 3) 核对（以平台章节状态为准，输出学时汇总）
python scripts/check_all.py --courses courses.json
```

想先确认会抓到哪些课，可单独运行 `python scripts/list_courses.py --state amac_state.json --out courses.json`
查看或手工调整清单；之后去掉 `--auto` 用 `--courses courses.json` 启动即可。

补测单课：`python scripts/fix_quiz_only.py <GUID> amac_state.json`  
校验单课：`python scripts/verify_one.py <GUID> amac_state.json`  
（输出首词必须是 `COMPLETE`；`INCOMPLETE` 含 `COMPLETE` 子串，不能用包含判断。）

### 在 WorkBuddy 中调用

直接说「帮我自动学完 AMAC 待学课程」「补做这门课的单元测验」「核对一下这些课算不算学完」即可。
`SKILL.md` 已覆盖这些触发词，会按标准流程执行。

## 常见问题

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 报 `isLogin=0` / 跳「下线」页 | 会话失效 | 重跑 `amac_sms_login.py`，不要复用他人 state |
| 抓不到课程 | 课程未加入「我的课程」，或标签为已完成 | 先在平台加入；要看已完成加 `--include-done` |
| 报「播放器不可用」 | 片尾 reload 导致 iframe 句柄失效 | 不要 reload；脚本用 300 秒纯轮询 |
| 「勾选 0 个选项」 | 测验 checkbox 是隐藏样式 | 点 `label`/容器，不要直接 `click()` |
| `INCOMPLETE` 误判为完成 | `INCOMPLETE` 含 `COMPLETE` 子串 | 按输出首词精确匹配 |
| 视频自动暂停 | 另一个 Chrome 抢焦点 | 运行期间不要开其他浏览器窗口 |
| 课程超时 | 学时多，单次运行有上限 | 属正常，重试会续播，不算失败 |

## 安全与合规

- 仅用于本人账号的本人课程，不替他人刷课或代考；所在机构对自动化学习的要求请自行确认。
- 会话不共享：`amac_state.json`、`courses.json`、`*.log` 含个人账号与课程信息，每人自己登录生成，
  不要提交或转发。仓库已带 `.gitignore` 忽略它们；另建目录运行时记得补上同样的规则。
- 只做真实浏览器观看与平台正常答题，不伪造进度、不绕过考试逻辑。
- 平台 UI 官方倍速上限 2.0x，脚本默认 3.0x 属超出档位用法，异常时自动降回 2.0x；
  实测学时照常累计，但风险自负。
- 按 **40~45 分钟/学时** 规划耗时；批量运行中不要启动新的 headless 校验脚本抢焦点，
  进度汇报只读日志（`batch.log` + 最新 `course_*.log`）。
- 改代码前先读 `references/technical-notes.md`，里面是平台接口、播放器机制、
  章节状态判定与测验定位的实测结论。

## 本地实测结果

以下为 2026-11-30 ~ 12-11 在本机账号上的实际运行结果，仅用于说明技能的能力边界，
不代表其他账号或环境下的效果。数据来自 `batch.log`、`batch_new.log`、`course_*.log`、`fix_quiz5.log` 与 `batch_result.json`。

| 课程 | 学时 | 章节/测验 | 最终校验 |
| --- | ---: | ---: | --- |
| 人工智能对金融行业的赋能、重塑与深远影响 | 0.5 | 2/2 | COMPLETE |
| 沪港通制度设计的总体框架 | 1.0 | 3/3 | COMPLETE |
| 建设强大国内市场，加快构建新发展格局 | 1.5 | 3/3 | COMPLETE |
| “十五五”规划下的投资机遇与大类资产配置 | 2.0 | 4/4 | COMPLETE |
| 不断巩固拓展经济稳中向好势头，实现“十五五”良好开局 | 2.5 | 4/4 | COMPLETE |
| 《公开募集证券投资基金主题投资风格管理指引》解读 | 2.5 | 3/3 | COMPLETE |
| 国际REITs市场概览 | 6.0 | 13/13 | COMPLETE |
| 《推动公募基金高质量发展行动方案》解读 | 1.0 | 2/2 | COMPLETE |
| **合计** | **17.0** | **34/34** | **全部完成** |

其中「不断巩固拓展经济稳中向好势头」首轮遗留 1 个未通过的单元测验，
用 `fix_quiz_only.py` 补测后通过；首批 7 门在 `batch_result.json` 中均为 `ok=true`。

「《推动公募基金高质量发展行动方案》解读」（12-11 补学）曾触发一个典型坑点：视频播完后平台后端已标记
`isFinish=2`（完成），但该课程页面 DOM 的章节 class 始终停在 `noLearnDone`，reload 也不刷新，
导致脚本一度反复重播。完成判定改为以平台 API `isFinish` 为权威后一次通过，
详见 `references/technical-notes.md`。

## 目录

```
SKILL.md                         技能说明与标准流程
references/technical-notes.md    平台机制与踩坑记录（改代码前必读）
scripts/amac_study.py            核心引擎：播放、倍速、防挂机、测验
scripts/batch_learn.py           批量调度（--auto 自动抓未完成课程）
scripts/list_courses.py          从「我的课程」抓未完成 GUID / 名称 / 学时
scripts/verify_one.py            单课权威校验
scripts/check_all.py             批量巡检 + 学时汇总
scripts/amac_sms_login.py        短信登录 + 滑块求解
scripts/solver.py                滑块缺口定位
scripts/fix_quiz_only.py         单元测验补测
assets/courses.example.json      课程清单模板
```

## 接口说明

脚本直连培训平台自用的未公开 HTTP 接口，并非官方开放 API，可能随版本变更或下线。
使用前请确认所在机构允许以自动化方式完成培训；接口契约与实测结论见
[references/technical-notes.md](references/technical-notes.md)。

## 许可

MIT，见 [LICENSE.txt](LICENSE.txt)。
