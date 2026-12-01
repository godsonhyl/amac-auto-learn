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

# 2. 拿课程 GUID
python scripts/list_courses.py --state amac_state.json

# 3. 写课程清单（参考 assets/courses.example.json）
cp assets/courses.example.json courses.json

# 4. 批量学
python scripts/batch_learn.py --courses courses.json --speed 3.0 > batch.log 2>&1

# 5. 核对
python scripts/check_all.py --courses courses.json
```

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
scripts/batch_learn.py    批量调度
scripts/verify_one.py     单课权威校验
scripts/check_all.py      批量巡检 + 学时汇总
scripts/amac_sms_login.py 短信登录 + 滑块求解
scripts/solver.py         滑块缺口定位
scripts/fix_quiz_only.py  补测
assets/courses.example.json     课程清单模板
```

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
> —— 这些含账号会话与个人课程信息。打包发布时平台不接受无扩展名文件，
> 因此本仓库未放 `.gitignore`，克隆后请自行补上。
