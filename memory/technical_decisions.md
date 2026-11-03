---
name: technical-decisions
description: 当前主分支的架构、配置、动作和错误处理边界
metadata:
  type: project
---

# 关键技术决策

更新时间：2026-10-19；核对代码：`ec78e8d`。旧方案的过程记录见 [开发历程](development_history.md)。

## 设备与模型边界

- `DeviceController` Protocol 位于 `seetouch/device/base.py`；PC 实现用 uiautomator2，Android 原生实现通过 DeviceBridge 调 Kotlin。
- `Reasoner.predict(instruction, screenshot, history) -> ActionOutput`，history 为 `list[StepRecord]`。不存在旧文档中的 `reason()` / `ReasoningResult` 接口。
- CLI 默认 Gemini，debug 默认 Doubao，两者通过 `--reasoner gemini|doubao|openai` 显式选择，共用 Reasoner 工厂。Android 新安装默认 OpenAI 兼容接口，已有豆包设置保留原后端；APK 未安装 Gemini SDK。
- OpenAI 适配器支持 Chat Completions / Responses，按配置选择，不在失败后自动切换协议。PC 要求 openai>=1.66.0；APK 固定 1.30.0，缺少 Responses resource 时通过认证 HTTP transport 请求。Android 两种后端均禁用 SDK 自动重试，PC 保留各自重试配置。
- 当前异常类型统一到 `core/exceptions.py`，旧模块保留导出以兼容调用。

## 配置的实际接入范围

CLI 先 `load_env()`，再用兼容 `AppSettings.from_env()`，读取设备、记录目录、最大步数和日志级别。Reasoner 自行读 key、模型等配置。已存在的环境变量优先于 `.env`。

| 配置入口 | 实际读取 |
|---|---|
| GeminiConfig.from_env | GEMINI_API_KEY / VLM_API_KEY、GEMINI_MODEL_ID |
| DoubaoConfig.from_env | VLM_API_KEY / DOUBAO_API_KEY、DOUBAO_API_URL、DOUBAO_MODEL_ID、SEETOUCH_THINKING_MODE |
| OpenAIConfig.from_env | OPENAI_API_KEY、OPENAI_MODEL_ID、OPENAI_BASE_URL、OPENAI_API_MODE、OPENAI_REASONING_EFFORT、OPENAI_TIMEOUT、OPENAI_MAX_RETRIES |
| AppSettings.from_env | SEETOUCH_DEVICE_SERIAL、SEETOUCH_RUNS_DIR、SEETOUCH_MAX_STEPS、SEETOUCH_LOG_LEVEL |
| AppListJsonSource | SEETOUCH_APPLIST_PATH，缺省 ~/.seetouch/applist.json |
| Android UI | SharedPreferences 按后端保存凭据；reasoner、key、Base URL、model ID、协议、reasoning effort、timeout、max steps、豆包 thinking 等经 JSON 传入 task_entry；确认超时、浮窗、TTS 等由 Kotlin 管理 |

`UnifiedConfig` 不是所有入口的配置事实来源。它定义的 max_consecutive_failures、max_open_misses、settle、采样参数等环境变量未全部接入 CLI/调试器组装；要调整现有运行行为需向 Runner/Reasoner 显式传参，不能只改 `.env` 就宣称生效。

Doubao 默认 thinking=enabled，旧默认模型历史验证不支持 auto。thinking 开关由使用者决定；优化延迟不应擅自关闭。Gemini 适配器当前未接入 thinking 或 reasoning_content，不代表服务本身无推理能力。

## OPEN：显示名与本机索引

1. 尝试持久化 learned cache。
2. 对本机索引中的显示名做 casefold、去空白/分隔符后精确匹配。
3. 唯一子串候选可直接启动；其余近似候选供 VLM 重选。
4. 内部调用允许已安装包名直通，prompt 要求 VLM 输出显示名。
5. 索引存在但未命中：抛 OpenAppNotFound，Runner 写入候选反馈；默认累计 3 次后升级视觉兜底。
6. 索引缺失/为空且缓存和包名路径均失败：回桌面并抛 OpenAppNeedsVisual。

PC 索引由 helper 导出并同步；Android 通过 DeviceBridge.launchableApps 提供。索引精确同名冲突当前取第一个，不要把它描述成所有歧义均拒绝。

缓存写入的实际条件：索引启动通过 `_try_launch` 且 `entry.label != request` 时写入，所以归一化精确匹配也可能写缓存；`verify_launch=None` 时跳过前台验证。视觉兜底则在非 OPEN 动作后检测到前台不同于 baseline 时写入，并非完成整个任务后才学习。未来应加固误学边界。

旧静态表/alias 已不在 AppLauncher 路径中，`app_table.py` 文件仍保留。旧包名 fuzzy 的假阳性不能与当前显示名候选机制混为一谈。

## 跨应用上下文

`core/app_context.py` 的 `AppTracker` 每步读一次 `current_app()`：识别应用→应用、应用→桌面、桌面→应用的切换，维护本次任务访问过的应用序列（有界、按最近访问排序），离开应用时保留该应用最后一步的 `screen_summary`（截断 200 字）。

提示词新增“当前前台应用”；发生切换时追加来源应用和离开时的界面摘要。`StepRecord.app` 与 `trace.jsonl` 的 `app` 字段记录每步所属应用，历史摘要逐步输出 `- 应用:`，跨应用归属不受 8 步窗口影响。切换写入 `interactions.jsonl` 的 `app_switch` 事件（from/to/显示名/离开摘要）。

显示名反查走 `DeviceController.app_label()` → `AppIndex.label_for()`；PC 依赖 `~/.seetouch/applist.json`，缺失时退回包名。桌面按已知 launcher 包名或包名含 `launcher`/以 `.home` 结尾识别，统一显示为“桌面”。`track_apps` / `SEETOUCH_APP_CONTEXT=0` 可关闭。该机制只传递上下文，不替模型搬运数据；切回应用仍用 OPEN，`app_start` 走主 Activity，可能丢失原页面状态。

## 动作、图像与等待

动作枚举为 CLICK/LONG_PRESS/TYPE/SCROLL/OPEN/BACK/WAIT/COMPLETE/ASK_USER/TAKE_OVER/ANSWER。设备操作由设备层执行，追问和接管交给 interaction 回调，ANSWER/COMPLETE 由 Runner 结束任务。增加动作时需核对 action、Runner、parser、prompt、相关入口及针对性测试；只有设备动作才需要扩展设备 Protocol 和实现。

坐标为 0–1000；设备层使用真实屏幕尺寸换算。`perception/screen.py` 负责缩放和编码，不存在单独的 image.py。Runner 在源头缩至最大宽度 720，上传和截图记录共用这一图像；Doubao/OpenAI 编码为 PNG data URL，Gemini 将 PIL Image 交给 SDK。

成功执行后默认 settle=1.0 秒，不计入 execution_time；WAIT 默认 1.5 秒并裁剪到 0.5–5 秒，不再附加 settle。界面加载较久仍需等待，不应仅靠 prompt 禁止重复点击。

## 错误与完成语义

parser 失败抛 ParseError，由 Reasoner 回退为 WAIT。OpenAI/Doubao 的 API 异常抛 VLMAPIError，由 Runner 中止并记录失败；OpenAI 空文本、截断输出也按错误处理。Gemini 仍在 API 异常时返回 COMPLETE，可能误记 completed，此缺陷尚未修复。

ANSWER 或 COMPLETE 可携带 answer/source_step；Session 仅把本次实际保存的截图关联为来源。status=failed 会中止并记录失败。答案关联不等于事实核验，模型声明结束也不等于实际任务成功。

Runner 默认连续执行失败 2 次、相同动作 3 次中止。OPEN 候选反馈的分支被计为 execution_success=True，表示控制流程已处理，不等于应用已打开。completed、动作执行返回和真实任务成功需区分。

## 事件和记录

EventBus 提供 screenshot_taken、reasoning_started、reasoning_done、executing 和 log。调试器分阶段显示截图、推理和执行结果；LogBridge 生命周期与任务绑定。

Doubao 从 message.reasoning_content 提取模型返回的推理字段并传给 StepResult/调试器。`trace.jsonl` 目前保存动作参数、摘要、执行标记、结构化 `execution`（状态、是否派发、效果、耗时、错误码、前后前台包名）、每步前台应用 `app`、notes、截图路径、usage、prompt_text 与计时，未保存完整 raw_output 或 reasoning_content；不能承诺离线回放可恢复全部模型输出。

执行结果与效果校验：CLICK/LONG_PRESS/SCROLL/BACK 在执行前后各读一次 UI 树和前台包名，TYPE 回读焦点输入框；`unchanged` 会以中文 notes 进入下一步历史。校验不调用模型，`SEETOUCH_VALIDATE_EFFECTS=0` 可关闭额外采样（effect=not_checked）。`execution_success` 仍表示控制流程是否处理成功，`status=rejected`（OPEN 未命中转候选/视觉兜底）不计为设备失败；效果结论只是启发式，不等于任务成功。

弹窗处理：`core/popups.py` 从 `ui_context()` 文本识别权限、更新、评分、广告和普通提示五类弹窗。Runner 在截图前处理：仅“以后再说/稍后/跳过/我知道了”等明确按钮会自动点击，权限弹窗只生成提示，不自动授权；任务文案含更新、评分、权限、跳过等词时不自动关闭。同一签名最多自动关 2 次（`max_popup_dismissals`），关闭结果复用 ActionResult 写入 `interactions.jsonl` 的 `popup` 事件；关闭后重新读取 UI 树再截图。截图后 Runner 用关闭后的界面重建 Observation 并覆盖 ui_context，prompt 里的控件列表与截图保持一致。识别依赖中文按钮文案，英文系统弹窗暂不识别；`SEETOUCH_POPUP_HANDLING=0` 可关闭。

Session 目录为 `<runs_dir>/<task_id>`，总结文件名是 summary.json，包含答案及来源字段；interactions.jsonl 保存控制、追问和接管边界，trace 也附带相关交互。暂停期间收到的旧预测可能连同 raw_output 保存在交互日志中，但普通步骤 trace 未保存完整输出；不能笼统宣称所有记录均无原始模型文本。2026-10-24 成员 C 的本地候选增加文本凭据脱敏和交互写入锁；不处理图片像素或清理旧数据，保护范围见 `docs/member-c-delivery.md`。

暂停关闭新动作入口；恢复时重新截图和推理，旧预测不会继续执行。ASK_USER 支持选项与文本，5 分钟未回答暂停；TAKE_OVER 在用户确认继续后重观察。CLI 未接入 interaction 回调，遇到交互动作以 interaction_unavailable 中止。2026-10-24 本地候选为 Web 增加带连接、实例、超时与失效检查的交互卡片，并复用 ExecutionControl。

## Android 构建和安全边界

AGP 9.2.1、Gradle 9.4.1、Chaquopy 17.0.0、Python 3.12、minSdk 30、compileSdk 36.1、targetSdk 36。Sync 任务把根 seetouch 包复制进构建目录，保持单一源码。

takeScreenshot 提供截图、dispatchGesture 提供点击滑动、ACTION_SET_TEXT 输入，PackageManager 提供应用索引。这与“使用无障碍 UI 树作为 VLM 观察输入”不同。

Android 任务页入口先 go_home；悬浮球入口从当前应用开始。无确认回调时拒绝敏感动作；2026-10-24 成员 C 本地候选把 App/浮窗/通知确认统一为默认 60 秒、可设 30～300 秒，并取消调试器自动批准。敏感判断根据待执行动作及目标节点进行，原任务关键词不能授予权限；确认后节点上下文变化则重新观察。自身 App 或通知控制界面不允许被自动截图、点击或输入，凭据节点扫描在派发锁外进行。

App 版本为 1.4 / versionCode 5，与 Python 包版本独立。无障碍浮窗在截图和自动操作前隐藏，避免遮挡；结果卡片、结束通知、本地评价和可选 TTS 已实现，完整说明及真机验收范围见 [Android 交互说明](../docs/android-interactions.md)。

SharedPreferences key 尚未应用层加密，备份配置未排除凭据/运行记录，诊断 Activity 仍 exported。具体风险和待办见 [隐私审计](../docs/privacy-audit.md) 与 [路线图](future_roadmap.md)。

## 2026-10-26 成员 C 兼容集成

主线 Harness v2 的结构化观测先过滤密码字段及 SeeTouch 控制节点，再用于提示词、落点校准和签名。敏感确认绑定校准后的最终 CLICK / LONG_PRESS 目标；用户同意后重新检查节点上下文。保留主线 PinnedInputs、ProgressLedger、RunBudget 和 LoopPolicy。

成员 B 的 ActionResult / focused_text 接口继续沿用。效果校验在暂停、接管或停止后不追加 UI / 焦点采样；已派发动作仍保留真实 dispatched 状态。Android focusedText 复用 TaskControl 屏障并拒绝密码节点，PC 回读先进行凭据页检查。结构化 execution_result 在进入内存历史及写盘前脱敏；固定回答、账本 notes、步骤日志和已知模型密钥使用同一 Session 隐私边界。来源、10 项新增集成回归和测试范围见 [兼容集成说明](../docs/member-c-integration.md)。

## 2026-10-29 password 元数据与人工接管

Issue #13 的本地候选在既有九列 uiNodes 的 flags 中增加 password，并通过 XML / rows / elements、两个设备适配器和 UiNode 保留为布尔值。节点正文与描述继续屏蔽，密码节点不作为自动落点候选。Runner 在观察、截图保存和实际派发边界补结构化标志检查，命中后复用 TAKE_OVER；不支持交互时明确中止。

弹窗派发后先复核控制状态和轮次，暂停/接管/停止时不新增 UI 回读；弹窗消失后出现密码页时，在接管前不继续截图，记录保留已经派发的真实结果。截图调用中发生页面切换则在保存前丢弃该图，不声称消除物理竞态。兼容、测试与限制见 [密码框保护说明](../docs/member-c-password-protection.md)。


### 2026-10-29 · #13 补强检查失败与最终派发

界面检查区分 clear / sensitive / unknown。生产设备不可读或扫描不完整时复用 TAKE_OVER，不判安全；bridge 增加只读 screenSafety 二项数组，九字段 uiNodes 仍兼容。Runner 不为同一检查重复读树，跨推理/截图/恢复边界仍重新检查。最终 Native 输入重新获取焦点并结合 inputType；截图结果晚到时检查原轮次。PC 入口检查失败不执行，输入错误不回退 send_keys。应用启动回退不得吞掉控制/安全拒绝；已派发动作保留记录，敏感页不再回读。测试 APK 的真实 Android 控件与确定性模型替身分开验证设备和决策路径，结果不冒充真机或真实模型验收。接口和限制见 docs/member-c-password-protection.md。
