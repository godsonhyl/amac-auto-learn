# AMAC 培训自动学习

中国基金业协会（AMAC）远程培训平台的自动化学习工具：短信登录 + 滑块求解、倍速观看、
防挂机答题、单元测验自动作答、批量调度，以及**以平台章节状态为准**的完成度校验。

> 面向本人账号的本人课程。只做真实浏览器观看与平台正常答题，不伪造进度、不绕过考试逻辑。
> 平台 UI 官方倍速上限 2.0x，脚本默认 3.0x 属超出官方档位的用法，风险自负。

## 它解决什么

| 手工做 | 本工具 |
|---|---|
| 坐在屏幕前等视频播完，20 分钟/学时 | 后台自动播，3.0x 下约 40 分钟/学时（含平台上报开销） |
| 中途弹出防挂机题，答错就白看 | 拦截接口拿到正确答案后自动作答 |
| 单元测验逐题翻资料 | 按平台返回的 `reference` 自动勾选并交卷 |
| 不知道哪门课到底算不算学完 | `verify_one.py` 按章节 class 权威校验，不信日志关键词 |
| 批量 7 门课要盯一整天 | `batch_learn.py` 逐课隔离、失败重试、断点续播 |

## 快速开始

```bash
pip install -r requirements.txt
playwright install chromium

# 1. 登录（弹出浏览器，你填手机号+验证码，滑块脚本自动过）
python scripts/amac_sms_login.py --state amac_state.json

# 2. 批量学（--auto 自动从「我的课程」抓「未学习」「学习中」的课程并写入 courses.json）
#    前提：先把要学的课加入「我的课程」
python scripts/batch_learn.py --auto --state amac_state.json --speed 3.0 > batch.log 2>&1

# 3. 核对
python scripts/check_all.py --courses courses.json
```

想先确认会抓到哪些课，可单独运行 `python scripts/list_courses.py --state amac_state.json --out courses.json`
查看或手工调整清单；之后去掉 `--auto` 用 `--courses courses.json` 启动即可。

补做测验（headless，不影响前台播放）：

```bash
python scripts/fix_quiz_only.py <GUID> amac_state.json
```

Chrome 路径可用 `AMAC_CHROME` 环境变量覆盖，未设置时自动探测 Windows / macOS / Linux。

## 目录

```
SKILL.md                  技能说明与流程
references/technical-notes.md   平台机制与踩坑记录（改代码前必读）
scripts/amac_study.py     核心引擎：播放、倍速、防挂机、测验
scripts/batch_learn.py    批量调度（--auto 自动抓未完成课程）
scripts/list_courses.py   从我的课程抓未完成 GUID/名称/学时
scripts/verify_one.py     单课权威校验
scripts/check_all.py      批量巡检 + 学时汇总
scripts/amac_sms_login.py 短信登录 + 滑块求解
scripts/solver.py         滑块缺口定位
scripts/fix_quiz_only.py  补测
assets/courses.example.json     课程清单模板
```

## 从 GitHub 安装与使用

仓库当前是公开的；open.workbuddy 版本因基础安全检测驳回，尚未上架，只能从 GitHub 获取。
前提：先把要学的课程加入平台「我的课程」；自动抓取只认其中的「未学习」「学习中」。

流程：安装 → 本人登录 → 自动抓取未完成课程 → 批量学习 → 平台权威校验。

> **兼容性说明**：本技能仅在 WorkBuddy 中完成验证。若在其他 Agent 中使用，遇到脚本或流程问题，
> 请直接让该 Agent 结合报错信息与 `references/technical-notes.md` 自行排查解决。

### 1. 安装

```bash
# 装成 WorkBuddy 技能：目录名保持 amac-auto-learn，SKILL.md 必须在根目录
git clone https://github.com/godsonhyl/amac-auto-learn.git ~/.workbuddy/skills/amac-auto-learn

cd ~/.workbuddy/skills/amac-auto-learn
pip install -r requirements.txt
playwright install chromium
```

浏览器用系统 Chrome；路径探测不到时用 `AMAC_CHROME` 环境变量指定。装完刷新或重启 WorkBuddy，技能列表里应出现「AMAC 培训自动学习」。

### 2. 两种调用方式

**在 WorkBuddy 里直接说**：例如「帮我自动学完 AMAC 待学课程」「补做这门课的单元测验」「核对一下这些课算不算学完」。SKILL.md 已覆盖这些触发词，会按标准流程走。

**直接跑脚本**（第一次建议用这个，过程更透明）：

```bash
python scripts/amac_sms_login.py --state amac_state.json          # 本人填手机号+验证码，滑块自动过
python scripts/list_courses.py --state amac_state.json --out courses.json  # 抓未学习+学习中
python scripts/batch_learn.py --courses courses.json --state amac_state.json --speed 3.0 > batch.log 2>&1
python scripts/check_all.py --courses courses.json                # 以平台章节状态为准核对学时
```

补测单课：`python scripts/fix_quiz_only.py <GUID> amac_state.json`
校验单课：`python scripts/verify_one.py <GUID> amac_state.json`（输出首词必须是 `COMPLETE`；`INCOMPLETE` 含 `COMPLETE` 子串，不能用包含判断）

### 3. 必须交代给使用者的约束

- **先加入我的课程**：自动抓取只认平台「我的课程」里的「未学习」「学习中」，没加入的课不会被发现；`--include-done` 才连已完成一起列。
- **会话不共享**：`amac_state.json`、`courses.json`、`*.log` 含个人账号与课程信息，每人自己登录生成，不要提交或转发。仓库已带 `.gitignore` 忽略这些文件。
- **只用于本人账号的本人课程**，不要替别人刷课或代考；所在机构对自动化学习的要求请自行确认。
- **倍速风险**：平台 UI 官方上限 2.0x，脚本默认 3.0x 属超出档位用法，异常时自动降回 2.0x；实测学时照常累计，但风险自负。
- **耗时预期**：按 **40~45 分钟/学时** 规划，不是 20 分钟；运行中不要开另一个 Chrome 抢焦点，视频会暂停。
- **片尾不要 reload**：会让播放器 iframe 失效、整章白跑；脚本在片尾是 300 秒纯轮询，不要改。
- **进度汇报只读日志**（`batch.log` + 最新 `course_*.log`），批量运行中不要启动新的 headless 校验脚本抢焦点。

改代码前先读 `references/technical-notes.md`，里面是平台接口、播放器机制、章节状态判定与测验定位的实测结论。

## 本地实测结果

以下为 2026-11-30 ~ 12-01 在本机账号上的实际运行结果，仅用于说明技能的能力边界，
不代表其他账号或环境下的效果。数据来自 `batch.log`、`course_*.log`、`fix_quiz5.log` 与 `batch_result.json`。

| 课程 | 学时 | 章节/测验 | 最终校验 |
|---|---:|---:|---|
| 人工智能对金融行业的赋能、重塑与深远影响 | 0.5 | 2/2 | COMPLETE |
| 沪港通制度设计的总体框架 | 1.0 | 3/3 | COMPLETE |
| 建设强大国内市场，加快构建新发展格局 | 1.5 | 3/3 | COMPLETE |
| "十五五"规划下的投资机遇与大类资产配置 | 2.0 | 4/4 | COMPLETE |
| 不断巩固拓展经济稳中向好势头，实现"十五五"良好开局 | 2.5 | 4/4 | COMPLETE |
| 《公开募集证券投资基金主题投资风格管理指引》解读 | 2.5 | 3/3 | COMPLETE |
| 国际REITs市场概览 | 6.0 | 13/13 | COMPLETE |
| **合计** | **16.0** | **32/32** | **全部完成** |

其中「不断巩固拓展经济稳中向好势头」首轮遗留 1 个未通过的单元测验，
用 `fix_quiz_only.py` 补测后通过；`batch_result.json` 中 7 门均为 `ok=true`。

## 三条最容易踩的坑

1. **片尾绝不 reload**。reload 会让播放器 iframe 句柄失效，触发「播放器不可用」，
   一章 90 分钟的视频白跑。正确做法是 300 秒纯轮询章节状态。
2. **测验 checkbox 是隐藏样式的**。直接 `click()` 会卡满 30 秒超时并静默失败，
   表现为「勾选 0 个选项」。要点它的 `label`/容器。
3. **`INCOMPLETE` 包含 `COMPLETE` 子串**。完成判定必须按输出首词精确匹配。

更多细节见 [references/technical-notes.md](references/technical-notes.md)。

## License

MIT，见 [LICENSE.txt](LICENSE.txt)。

> 仓库里请勿提交 `amac_state.json` / `courses.json` / `*.log` / `__pycache__/`
> —— 这些含账号会话与个人课程信息。仓库已带 `.gitignore` 忽略它们；
> 如果自己另建目录运行，记得补上同样的忽略规则。
