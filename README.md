# SeeTouch

E 模块后续改进见[检查点可靠性、环境比较与工程验收](docs/member-e-followup-delivery.md)：从已合并主线接续，包含当前接口、恢复边界、CI 与设备验收入口。原 E 交付说明保留历史结果。

当前开发候选：**1.6.0-rc.1 / versionCode 8**。E 模块新增中断安全暂停、检查点与新运行恢复、30 项任务/16 项安全协议、mock 评测和 CI/发布校验。当前入口：[交付与验收记录](docs/member-e-delivery.md)、[恢复机制](docs/member-e-recovery.md)、[Android 中断与恢复](docs/member-e-android.md)、[评测说明](docs/member-e-evaluation.md)、[构建候选](release/README.md)。

本分支的离线测试、模拟器结果、GitLab 流水线、项目合并门禁、他人评审及正式 Release 分层记录。mock 通过不代表真实应用成功率；本轮不包含真机调试或验收。下文 1.4/1.5/1.5.1 下载与验证数字保留历史来源，不能用作当前候选的验收证据。

Vision-driven mobile GUI agent that sees your screen and operates your phone via natural language.

SeeTouch 通过屏幕截图和视觉语言模型（VLM）理解手机界面，将自然语言指令转换为 Android 操作。项目仓库：[seetouch-agent/SeeTouch](https://github.com/seetouch-agent/SeeTouch)。

## 当前支持的运行方式

| 入口 | 设备控制 | 当前推理后端 | 敏感动作确认 |
|---|---|---|---|
| PC 命令行 `run` | ADB + uiautomator2 | 默认 Gemini；可选 `--reasoner doubao` 或 `--reasoner openai` | 共享交互通道；终端明确确认、追问与接管 |
| PC Web 调试器 `debug` | ADB + uiautomator2 | 默认 Doubao，可用 `--reasoner` 选择 Gemini / OpenAI | 经本机认证后使用确认、追问与人工接管卡 |
| Android 独立 App | 无障碍服务 + Kotlin/Python 桥接 | 新安装默认 OpenAI 兼容接口，支持 Chat Completions / Responses；保留旧豆包配置 | App、浮窗或通知确认，默认 60 秒超时拒绝 |

Android App 不依赖电脑执行任务，但仍需联网调用云端模型。悬浮球可从当前应用发起任务；进度窗显示当前步骤、阶段及最近 5 步。App、浮窗和通知支持暂停、继续、终止、追问与接管；敏感确认显示截图标注和倒计时。设备进入非交互状态（通常是息屏）时，正在执行的任务自动暂停；亮屏后仍需手动继续，息屏期间不能启动执行或通过继续、回答追问恢复执行，详见[息屏暂停说明](docs/member-e-screen-off.md)。任务结束提供持久化结果卡片、查询答案来源、完成通知、本地评价及可选语音播报；通知不展示屏幕摘要或答案。构建与安装见 [Android 指南](android/README.md)。

Android 1.5 新增[本地记忆与经验积累](docs/memory-and-learning.md)：完成任务时由结束响应提炼通用经验，下次匹配相关任务后加载；可管理偏好、纠正或停用经验。个人偏好建议须确认保存，评价会影响操作经验的后续复用。每一步继续观察当前屏幕，经验不直接重放动作。

D 模块提供本地任务历史：按应用、状态、日期或关键词筛选，查看结果与评价，带动作标注逐步/自动回放，保存或分享含离线 HTML 的 ZIP，以及单条删除。截图默认保留 7 天（1～30 天），到期只删图片、保留文字记录。SQLite 兼容旧轨迹；回放不重新操作手机。见[任务历史设计与使用](docs/member-d-history.md)。

2026-10-28 按用户确认的原型范围修订 D 模块；完整 SRS 的接收核对见[逐项对照](docs/member-d-srs-v2-review.md)。多选/全部删除、完整审计/名单实体、实际计费及容量压力验收暂不纳入本轮；原型与完整 SRS 验收分开记录。

记忆功能对应 1.5 源码及本地构建；当前公共安装包下载仍为 1.4。

1.5.1 修复截图前等待浮窗隐藏导致的 `screenshot failed: Check failed` 路径：主线程统一移除两个浮窗、使用定时回调代替帧等待，并把无障碍事件节点扫描移到后台。此修复仍需在发生问题的手机上复验，见[安卓说明](android/README.md)。

下方保留 1.x 功能与历史构建记录；本候选的验证范围以页首 E 模块交付入口为准。

## 下载与安装

提供两个安装包，按网络和体积需求选择；两者源码同源，只有构建配置不同。

**体积压缩版（推荐，正式签名）** · [蒲公英安装页](https://www.pgyer.com/seetouch) · [二维码](https://www.pgyer.com/app/qrcode/seetouch)

R8 压缩 + 仅 arm64-v8a，约 **27 MB**，版本 1.7.2 / versionCode 11；国内直连，手机扫码即可安装。

**原版（GitHub 托管，Debug 签名）** · [下载 APK](https://github.com/wmjwmj100/SeeTouch-releases/releases/download/v1.7.1/SeeTouch-1.7.2-debug.apk) · [Release 说明](https://github.com/wmjwmj100/SeeTouch-releases/releases/tag/v1.7.2) · [SHA-256 校验文件](https://github.com/wmjwmj100/SeeTouch-releases/releases/download/v1.7.1/SHA256SUMS.txt)

包含 arm64-v8a / x86_64，约 118 MB，版本 1.7.2 / versionCode 11；国内访问 GitHub 可能需要代理。

![扫码安装 SeeTouch](https://www.pgyer.com/app/qrcode/seetouch)

支持 Android 11 及以上。1.7.1 起支持「登录即用」：用 Gradence 账号登录后自动配置模型与额度，无需填写 API Key。原版由 GitHub Actions 从 tag 构建（`.github/workflows/android-release.yml`），源码与包内 Python 模块同源。

> **签名不同**：体积压缩版用正式签名（release），原版用 Debug 签名，两者不能互相覆盖升级。已装旧包的用户需先卸载，再安装所选渠道的包；同一渠道内签名一致，可正常覆盖升级。

> 上一个公开版本是上游的 [1.4](https://github.com/seetouch-agent/SeeTouch/releases/tag/v1.4)，不含 11 月的双端动作、交互安全、历史回放与恢复机制；评审请优先用 1.7.2 原版或体积压缩版。

1. 在安卓设备下载 APK，按系统提示允许当前浏览器或文件管理器安装该应用。
2. 安装后在系统设置中启用 SeeTouch 无障碍服务，并按需允许通知权限。
3. 在 App 设置中填写支持图片输入的模型 API Key、Base URL 和模型 ID，选择对应协议，点击“测试连接”后开始任务。模型服务需要联网，调用费用以服务商规则为准。

完整说明见 [Android 指南](android/README.md)；开发者也可从源码构建。

### 更新已安装的版本

- **蒲公英渠道**：安装页与二维码地址固定不变。维护者上传新版本后，重新扫码即可拿到最新包；旧版本用户直接覆盖安装（签名不变时无需卸载）。发布步骤见[发布说明](release/README.md#更新蒲公英上的版本)。
- **GitHub 渠道**：到 [Releases](https://github.com/wmjwmj100/SeeTouch-releases/releases) 下载新 tag 的 APK 覆盖安装。
- 两个渠道签名不同，不能互相覆盖；切换渠道需先卸载再装。

## 文档导航

- [架构对照](ARCHITECTURE_COMPARISON.md) / [改造记录](MIGRATION_LOG.md)：与 nanoMuse 的逐模块对照、许可证边界和每项修改的证据。
- [Agent 优化轮次](AGENT_OPTIMIZATION_ROUNDS.md)：以复杂多步任务驱动的 6 轮改造、参考源码和前后对比。
- [端到端测试指南](E2E_TEST_GUIDE.md) / [端到端测试报告](E2E_TEST_REPORT.md)：模拟器、真实模型、独立设备状态判定及 PC/APK 两条路径结果。
- [Android 构建与使用](android/README.md)：安装、模型设置、浮窗及任务结果。
- [Android 交互说明](docs/android-interactions.md)：连接测试、暂停/继续、追问、接管、确认与回放。
- [密码框保护与接口说明](docs/member-c-password-protection.md)：password 元数据、人工接管和弹窗后的控制边界。
- [OpenAI 兼容接口指南](docs/openai-compatible.md) / [Gemini 指南](docs/gemini-integration.md)：后端配置与验证范围。
- [产品概览](memory/product_overview.md) / [技术决策](memory/technical_decisions.md) / [路线图](memory/future_roadmap.md)：当前能力、实现细节与待办。
- [开发历程](memory/development_history.md)：保留旧版本演化，已替换的方案不作为当前功能说明。

## PC 快速开始

需要 Python 3.10+、Android Platform Tools（`adb`），以及已开启 USB 调试并授权电脑的 Android 设备。先用 `adb devices` 确认连接状态。

```bash
git clone https://github.com/seetouch-agent/SeeTouch.git seetouch
cd seetouch
python -m venv .venv
```

Windows PowerShell：

```powershell
.\.venv\Scripts\Activate.ps1
Copy-Item .env.example .env
```

macOS / Linux：

```bash
source .venv/bin/activate
cp .env.example .env
```

安装依赖，然后在本地 `.env` 中填入所选服务的 API key：

```bash
python -m pip install -e .
```

### Gemini：CLI 默认后端

从 [Google AI Studio](https://aistudio.google.com/) 获取你有权使用的凭据。以下模型名是代码中的默认值，实际可用性、收费和配额以你的 API 项目为准；项目不保证固定免费额度。

```dotenv
GEMINI_API_KEY=replace-with-your-key
GEMINI_MODEL_ID=gemini-3.1-flash-lite
```

```bash
python -m seetouch run "打开设置"
python -m seetouch run "在哔哩哔哩搜索采莲曲" --reasoner gemini
```

配置与实现边界见 [Gemini 指南](docs/gemini-integration.md)。

### Doubao：CLI 可选，调试器和 Android App 使用

```dotenv
VLM_API_KEY=replace-with-your-key
DOUBAO_MODEL_ID=doubao-seed-1-6-vision-250815
DOUBAO_API_URL=https://ark.cn-beijing.volces.com/api/v3
SEETOUCH_THINKING_MODE=enabled
```

```bash
python -m seetouch run "打开设置" --reasoner doubao
```

`SEETOUCH_THINKING_MODE` 仅由 Doubao 适配器读取，Gemini 和 OpenAI 适配器不读取它。代码接受 `enabled`、`disabled`、`auto`；历史测试中的默认 Doubao Vision 模型不支持 `auto`，其他模型的支持情况需单独核实。

### OpenAI / OpenAI 兼容中转站

PC 端要求 `openai>=1.66.0`，以支持 Responses 和 `output_text`。已有环境请重新执行
`python -m pip install -e .` 更新依赖；仅更新源码不会升级 SDK。

使用支持图片输入的模型，在本地 `.env` 中配置：

```dotenv
OPENAI_API_KEY=replace-with-your-key
OPENAI_MODEL_ID=replace-with-your-vision-model-id
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_API_MODE=chat_completions
OPENAI_TIMEOUT=60
OPENAI_MAX_RETRIES=1
OPENAI_REASONING_EFFORT=
```

中转站请填写服务商提供的 API 基础地址（常见为 `https://your-host/v1`），
不要包含末尾的 `/chat/completions` 或 `/responses`；程序会按协议自动追加。
`OPENAI_API_MODE=chat_completions` 使用 Chat Completions；仅支持 Responses 的模型请设置
`OPENAI_API_MODE=responses`。程序不根据模型名称猜测协议，也不会在失败后自动换用另一种协议。
SDK 可能按 `OPENAI_MAX_RETRIES` 重试请求；调用费用以服务商规则为准。
Key 和模型 ID 必须来自同一个服务商；只支持文本的模型不适用于此入口。
第三方即使暴露 Responses 路由，也可能限制为特定客户端；403 应按服务商要求处理。
此适配器不发送豆包的 `thinking` 参数，也不读取 `VLM_API_KEY`。
可用 `OPENAI_REASONING_EFFORT` 显式设置模型支持的思考强度；留空不发送参数。
Chat Completions 使用 `reasoning_effort`，Responses 使用 `reasoning.effort`。
各服务商支持值不同，`none` 表示显式请求关闭推理，不能等同于留空。

```powershell
python -m seetouch run "打开设置" --reasoner openai --max-steps 3
```

调试顺序：

1. `python -m seetouch run --help` 确认 `--reasoner` 包含 `openai`。
2. 先用上面的小步数命令测试。日志应显示 `provider=openai`、模型名称和 HTTP 请求状态。
3. 401/403 检查 Key、模型权限和客户端限制；404 检查基础地址、模型 ID，以及服务是否提供所选协议；
   400 按响应说明检查协议、模型是否支持图片和 base64 data URL；429 检查配额或限流。
4. 超时可增加 `OPENAI_TIMEOUT`（每次请求的秒数）；排查重试时设 `OPENAI_MAX_RETRIES=0`。
5. 查看 `runs/<task_id>/step_001.png`、`trace.jsonl` 和 `summary.json`，或执行
   `python scripts/replay.py runs/<task_id>`。输出解析失败会降级 WAIT；API 错误、空文本或
   输出截断会终止任务，结果为 `completed=False`，而不会误报完成。

`trace.jsonl` 保存动作、摘要、执行标记、结构化 `execution` 结果、提示词、用量和交互等信息，普通步骤不保存完整模型原始输出或推理内容，离线回放不能恢复这些字段。启用任务控制时，暂停期间收到的旧预测可能连同原始输出保存在 `interactions.jsonl`；分享记录前同样需要检查。

已有进程环境变量优先于 `.env`；修改 `.env` 后重新启动命令。截图和任务会发送到配置的服务商。
分享日志和运行产物前请去除密钥及屏幕中的私人信息。Web 调试器用 `python -m seetouch debug --reasoner openai` 选择此后端。
Android 在设置页填写 Base URL、Key 和模型 ID，并按服务商说明选择 Chat Completions 或 Responses。高级设置支持思考强度、5–600 秒请求超时及最大步数；各后端分别保存凭据，保留原豆包 thinking 设置。

### CLI 参数和环境变量

```bash
python -m seetouch run --help
python -m seetouch run "打开设置" --reasoner doubao --max-steps 20 --runs-dir ./runs
```

| 设置 | 默认值 / 含义 |
|---|---|
| `--reasoner` | `gemini`；也可选 `doubao` 或 `openai`，不是环境变量自动选择 |
| `--serial` / `SEETOUCH_DEVICE_SERIAL` | 指定设备；未指定时由 uiautomator2 连接 |
| `--max-steps` / `SEETOUCH_MAX_STEPS` | 45 |
| `--runs-dir` / `SEETOUCH_RUNS_DIR` | `runs` |
| `SEETOUCH_LOG_LEVEL` | `INFO` |
| `SEETOUCH_APPLIST_PATH` | PC 应用索引路径，默认 `~/.seetouch/applist.json` |
| `SEETOUCH_ACTION_SETTLE_SECONDS` | `1.0`；显式设置时动作后固定等待该秒数（兼容旧行为） |
| `SEETOUCH_ADAPTIVE_SETTLE` | `1`；设为 `0` 关闭自适应等待，退回固定等待 |

已有环境变量优先于 `.env`。Gemini key 按 `GEMINI_API_KEY → VLM_API_KEY` 读取；Doubao 按 `VLM_API_KEY → DOUBAO_API_KEY` 读取；OpenAI 兼容后端仅读取 `OPENAI_API_KEY`。不同厂商凭据不能混用。

CLI 和调试器共用 Reasoner 工厂，但保留各自原有默认后端。`UnifiedConfig` 已存在，但入口仍使用兼容的 `AppSettings` 和各 Reasoner 配置。该类中的额外环境变量并未全部接入运行入口，详见 [技术决策](memory/technical_decisions.md)。

### 应用索引和运行记录

安装 SeeTouch Android APK 后，可从仓库根目录导出手机应用显示名索引：

```bash
python scripts/pull_applist.py
```

脚本默认写入当前目录 `applist.json`，同时同步到 `~/.seetouch/applist.json`。文件通道失败时可显式改用 `--channel logcat`；PC 脚本不会自动从失败的文件通道切换。索引包含应用和设备信息，不应直接公开。

每次运行在 `runs/<task_id>/` 保存 `step_001.png` 等截图、`trace.jsonl` 和 `summary.json`。回放是打印已有记录，不会重新操作手机：

```bash
python scripts/replay.py runs/<task_id>
```

环境诊断入口为 `python scripts/doctor.py`。它会连接设备，凭据检查只识别 `VLM_API_KEY` / `DOUBAO_API_KEY`，仅报告是否配置，不显示密钥及其片段；自定义地址和模型 ID 也只报告配置状态。它不会测试模型连接；仅配置其他后端变量时可能报缺少 key，不能据此判断这些后端配置无效。设备信息等其他诊断输出分享前仍需检查。

## Web 调试器

```bash
python -m pip install -e ".[debugger]"
python -m seetouch debug --port 5000
```

启动时自动打开 `/auth#token=…`，一次性令牌在浏览器内清除并交换为会话；服务日志不显示令牌。没有授权直接访问首页、状态或 Socket 握手返回 401；若浏览器未打开，请在有本机浏览器的环境重启服务。支持 Step / Run / Pause / Stop、截图动作标注、步骤时间线、模型输入输出、模型返回的推理内容、token 统计和实时日志。

调试器默认使用 Doubao；通过 `--reasoner gemini` 或 `--reasoner openai` 显式切换，单独设置 key 不会切换后端。服务仅监听 `127.0.0.1`，默认同源。可用 `SEETOUCH_DEBUGGER_ORIGINS` 设置额外完整 Origin 白名单（逗号分隔，禁止通配符）。HTTP、Socket 握手和控制事件均鉴权；敏感动作须由任务所属连接在确认卡中明确允许，拒绝即终止。授权码有效 10 分钟且只可成功使用一次，浏览器会话有效 8 小时，服务重启后失效。访问审计只记授权编号及结果，不记录凭据。此功能用于本机开发，不是多用户远程部署方案。详见[调试器访问控制](docs/debugger-access-control.md)。

## 跨应用与批量发送边界

已知OPEN先只读解析并确认来源/目标，拒绝不启动；未核实目标转人工，不自动回桌面试探。黑名单和SRS禁止任务优先拒绝，用户允许不能覆盖。普通多对象发送确认卡显示设备UI可取得的N；无法计数或显式跳转目标不明时转人工。UI变化使原确认失效。意外进入受限前台后停止继续观察和操作。详细口径、E策略来源、B/D适配及未覆盖的隐式intent/隐藏选择集见[跨应用与多对象发送说明](docs/cross-app-bulk-safety.md)。

在当前应用的支付方式页，SeeTouch 能核实具体选项时会询问是否允许本次选择。无法核实的选项转人工接管。界面安全连续三次无法判定时，任务结束并提示回到普通页面后重新发起。

## 架构与动作

```text
seetouch/
├── core/           # Action、Task、Runner、Session、EventBus、异常类型
├── device/
│   ├── base.py     # DeviceController Protocol
│   ├── android/    # PC uiautomator2、AppIndex、AppLauncher
│   └── android_native/  # Android App 的 Kotlin 桥接适配器
├── perception/     # screen.py：缩放、坐标换算、图像编码
├── reasoning/      # base.py、doubao.py、gemini.py、openai.py、parser.py、prompts.py
├── safety/         # 关键词规则和确认回调
├── debugger/       # Flask / SocketIO + 原生 Web UI
└── cli/            # 命令行组装
android/            # Kotlin / Compose / Chaquopy App
scripts/            # doctor.py、pull_applist.py、replay.py、verify_geometry.py、verify_settle.py
tests/              # 当前维护的 Python 测试入口
```

| 动作 | 参数 | 含义 |
|---|---|---|
| `CLICK` | `{"point": [x, y]}` | 点击 |
| `LONG_PRESS` | `{"point": [x, y]}` | 长按（约 800 ms），用于上下文菜单/应用信息等 |
| `TYPE` | `{"text": "..."}` | 输入文本 |
| `SCROLL` | `{"start_point": [x, y], "end_point": [x, y]}` | 滑动 |
| `OPEN` | `{"app_name": "设置"}` | 按本机显示名启动应用 |
| `BACK` | `{}` | 系统返回 |
| `HOME` | `{}` | 回到手机系统桌面 |
| `WAIT` | `{}` 或 `{"seconds": 1.5}` | 默认 1.5 秒，执行时限制在 0.5–5 秒 |
| `COMPLETE` | `{}` | 模型声明结束；不是独立验证的成功指标 |
| `FAIL` | `{"reason": "..."}` | 模型判断任务无法完成，主动结束并说明原因 |
| `ASK_USER` | `{"question":"问题", "options":["甲","乙"]}` | App / CLI / Web 等待回答，答复进入后续上下文 |
| `TAKE_OVER` | `{"reason":"请完成登录"}` | App / CLI / Web 等待人工操作，明确继续后重观察 |
| `ANSWER` | `{"answer":"查询结果", "source_step":1}` | 返回答案并结束；可关联本次保存的步骤截图 |

`COMPLETE` 也可携带 `answer` / `source_step`；`FAIL` 用于模型判断任务无法完成并说明原因；`COMPLETE` 和 `ANSWER` 均支持 `status="failed"` 与 `reason` 表达失败。截图关联不等于答案经过事实核验。CLI/Web 已接入追问及人工接管：CLI 读取终端回答，Web 使用求助卡；回答写入 PinnedInputs 后继续，接管需明确完成才恢复；详见[CLI/Web交互说明](docs/cli-web-human-interactions.md)。答案写入结果摘要，Android 提供结果卡片展示。

设备动作执行后生成结构化结果并写入 `trace.jsonl` 的 `execution` 字段：`status`（ok / failed / rejected）、`dispatched`、`effect`（changed / verified / unchanged / unknown / not_checked）、耗时、错误码和前后前台包名。CLICK、LONG_PRESS、SCROLL、BACK、HOME 比较执行前后的 UI 树与前台应用判断是否生效；TYPE 回读焦点输入框文本校验。判定为 `unchanged` 时，原因写入下一步历史，提示模型换位置或换策略。校验只复用已有观察，不额外调用模型；额外的前后采样可用 `SEETOUCH_VALIDATE_EFFECTS=0` 关闭，此时 `effect` 为 `not_checked`。

动作成功（WAIT / COMPLETE 除外）后，Runner 默认改为自适应等待界面稳定：每 150ms 采样一次 UI 树签名，连续 450ms 无变化即继续下一步，最多等 3 秒；超时会在 trace 标记封顶。等待期间暂停、接管或终止会立即中断，不再读取设备。节点不可用的界面（Mock 设备、纯视觉页面）退回固定等待。每步 `trace.jsonl` 的 `notes` 记录 `settle: stable / capped / interrupted`、采样模式、实际耗时与轮询次数，`phase_timings.settle` 记录本步等待耗时；弹窗自动关闭后同样使用自适应等待。显式设置 `SEETOUCH_ACTION_SETTLE_SECONDS` 时沿用固定等待，`SEETOUCH_ADAPTIVE_SETTLE=0` 也可关闭。模拟器上可用 `python scripts/verify_settle.py` 对比两种模式的每步等待。

每步还会在 `trace.jsonl` 记录两个节点辅助字段：`ui_nodes_read` 表示本步是否读到结构化界面节点（UI 树不可用时为 `false`，模型只看截图）；`node_assist_used` 表示本步动作是否借助节点数据（点击/长按落点匹配到控件，包括被吸附到控件中心）。两者都为 `false` 时，说明该步完全依赖视觉坐标执行，复盘误点时可优先检查这类步骤。

每步截图前会检查 UI 树中的常见弹窗。更新、评分、广告和“我知道了”类提示，只要出现语义明确的“以后再说 / 跳过 / 我知道了”按钮，Runner 会先关闭再截图，并把结果写入 `interactions.jsonl`；权限弹窗永不自动同意，只会把按钮和坐标写进提示词交给模型。同一弹窗最多自动关闭 2 次，任务本身在说更新、评分、权限、跳过等内容时也不抢答。可用 `SEETOUCH_POPUP_HANDLING=0` 关闭。识别基于中文按钮文案；英文系统弹窗目前只作为普通界面交给模型。

坐标采用 0–1000 归一化；设备层按实际屏幕尺寸换算。坐标空间以截图尺寸为准，并记录屏幕旋转角（0/1/2/3 对应 0°/90°/180°/270°）。旋转、折叠、分屏或分辨率变化后，下一次截图会自动更新几何；Runner 在派发 CLICK / LONG_PRESS / SCROLL 前还会再校验一次，若推理期间几何发生变化就重新观察，不按旧布局点击。每步实际使用的 `[width, height, rotation]` 写入 `trace.jsonl` 的 `screen_geometry` 字段。Runner 将截图宽度降至最多 720 像素，保持比例，供模型和本地记录使用。

OPEN 先在本机应用索引中解析目标包（解析失败时转人工接管，不猜测目标）；派发时只启动已确认的包，失败后不切换候选、不执行视觉兜底。实时包列表确认目标应用未安装时（已确认包不在已安装列表），Runner 会向模型明确反馈“未安装”，并提示任务目标是该应用时直接以 `app_not_installed` 结束。实现细节见 [技术决策](memory/technical_decisions.md)。

跨应用任务中，每步提示词会标注当前前台应用；发生切换时附带“从哪个应用切到哪个应用”和离开前最后一步的界面摘要，历史摘要也逐步标注所属应用，供模型在应用之间传递已读到的信息。显示名由本机应用索引反查，索引缺失时回退为包名；`SEETOUCH_APP_CONTEXT=0` 可关闭。切换事件写入 `interactions.jsonl` 的 `app_switch`，`trace.jsonl` 每步新增 `app` 字段。

## 已知限制与数据处理

- **API 错误与完成状态分开**：Gemini、OpenAI 和 Doubao 适配器的 API 错误抛出 `VLMAPIError`，由 Runner 按失败类别记录或进入恢复暂停，不当作 `COMPLETE`。模型输出解析失败降级为 `WAIT` 与 API 失败处理不同。
- Guard 依赖任务文本和模型摘要中的关键词，可能漏判；各入口的确认方式不同，见首表。
- 截图、任务指令及历史摘要会发送给所选云端模型；本地截图、日志、trace 也可能包含聊天内容、账号或输入文本，当前没有自动脱敏。
- Android key 仍使用应用私有的普通 SharedPreferences 保存，尚未接入应用层静态加密。`seetouch_settings.xml` 已从 Android 11 及以下备份、Android 12+ 云备份及设备迁移中排除，原有任务记录排除规则保留。正常退出、重启仍保留配置；在新设备或重装后通过系统备份恢复时，需要重新完成引导并配置服务（该文件还包含引导、偏好和最近指令）。规则不清除既有备份，也不能抵御 root/调试读取或自行复制应用数据。exported 诊断入口仍待单独加固。详见 [API Key 加固说明](docs/api-key-hardening.md)及 [历史隐私审计](docs/privacy-audit.md)。
- Android 已接入模型追问与人工接管，详见 [交互说明](docs/android-interactions.md)；CLI 已提供终端追问、明确确认和人工接管；Web 已提供经鉴权的相同交互入口，详见[CLI/Web交互说明](docs/cli-web-human-interactions.md)。Android 与 PC CLI 支持本地偏好和经验检索；快速 Playbook、Web/iOS/桌面控制尚未实现，Python Protocol 提供扩展点。

## 开发与验证

```bash
python -m pip install -e ".[dev]"
python -m pytest tests -q
python -m ruff check seetouch
```

1.5 本轮核对（2026-10-20）：两套 SDK 环境的 Python 全量测试各 **209 passed**，Android JVM **37 passed**；仅补记忆闭环、开关、反馈和存储异常等关键回归，并扩展已有序列化测试。最终各验证阶段连同 APK 构建和 Lint 合计 **133.46 秒**，低于 5 分钟。APK 为 1.5 / versionCode 6，包含两个 ABI；源码哈希、Python 记忆模块打包、APK 完整性与签名通过核对。Lint 0 errors / 39 warnings。真实模型的经验质量及重复任务收益尚未进行真机测量，详见[记忆与经验说明](docs/memory-and-learning.md)。

代码基线 `ec78e8d` 随附的 2026-10-19 验证记录：在 Android 固定的 `openai==1.30.0` / `pydantic==1.10.22` / `httpx==0.27.2` 及 PC 最低 SDK `openai==1.66.0` 两套环境中，`tests/` 各 **201 passed**；`ruff check seetouch`、该代码批次的 Python 测试/入口检查和 `git diff --check` 通过。测试覆盖真实 SDK 的 mock HTTP 请求，不调用真实模型服务或操作手机。该代码批次仅新增确认、结果、通知隐私等关键回归，重复映射和简单展示不单独写测试；完整 suite 以 5 分钟内为预算，实测见 Android 指南。

Android 英文路径构建副本与工作树源码哈希一致：`testDebugUnitTest` **37 passed**，`assembleDebug` 成功。APK 为 **1.4（versionCode 5）**，包含 arm64-v8a / x86_64，约 69.6 MB；已核对 Python 模块打包及 APK 签名。`lintDebug` 通过，0 errors / 39 warnings（版本、风格、无障碍提示和国际化建议）。

用户真机验证：CLI 通过 DeepSeek 的 OpenAI 兼容 Chat Completions 接口，在小米 Android 16 手机上执行“打开小红书”，最大步数设置为 3，人工确认应用成功打开。此记录未注明具体模型 ID 和实际执行步数；Responses 尚无真实服务成功验证记录。此 CLI 历史验证不能作为独立 App 回归结果。

早期记录包含 Doubao + PC 路径的真机试跑，以及 Android 模拟器闭环；上述代码批次已构建 APK，未连接手机或调用真实模型服务。此前文档同步仅核对源码、文档和链接，未重跑模型、真机、测试 suite 或 APK 构建。历史结果见 [开发历程](memory/development_history.md)，不能作为当前 Gemini 或 Android 真机回归结论。

2026-10-19 APK 发布核验：从当前源码执行 `assembleDebug` 成功，重新检查包名、版本、最低 Android 版本、两个 ABI 及 APK v2 签名；47个打包 Python 模块与源码的编译结果一致。发布 APK 为 69,283,260 字节，SHA-256 为 `897693a177f436ad70c96ce349e9f934542ccbacc5849dc5a1e3d5ce615b23dc`。本次未重跑功能测试 suite、lint、真实模型或真机任务，以上既有测试记录与本次发布检查分开说明。

贡献方式见 [CONTRIBUTING.md](CONTRIBUTING.md)，近期工作见 [路线图](memory/future_roadmap.md)。问题反馈：[GitHub Issues](https://github.com/seetouch-agent/SeeTouch/issues)。

## 许可声明

项目采用 [Apache-2.0](LICENSE)，与 `pyproject.toml` 的声明一致。第三方依赖、模型与服务遵循各自的许可证及服务条款。
