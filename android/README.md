# SeeTouch Android

当前候选为 **1.6.0-rc.1 / 8**，版本统一取自 `../release/version.properties`。最新恢复机制与已知限制见 [Android 中断与恢复](../docs/member-e-android.md)，构建/签名/校验见 [发布候选入口](../release/README.md)，实测结果见 [交付记录](../docs/member-e-delivery.md)。本页较早安装包与测试数字属于各自注明的历史批次。

独立 Android GUI Agent App，同时保留供 PC 导出应用索引的 helper 入口。任务在手机上执行，模型推理调用云端 Doubao 或用户选择的 OpenAI 兼容服务，不是离线模型。

核对日期：2026-10-20；当前工作树为 1.5.1，包含本地记忆与经验积累，以及截图前浮窗等待修复。

## 架构与构建配置

Kotlin/Compose 提供 UI、前台 Service、无障碍截图/手势和 `DeviceBridge`；Chaquopy 嵌入 CPython 3.12，复用仓库根的 `seetouch/` 包。Gradle 的 `syncSeetouchPython` 任务先复制源码到构建目录，源码合并任务依赖该 Sync 任务；修改 Python 后必须重新构建并安装 APK。

| 项目 | 当前配置 |
|---|---|
| applicationId / namespace | `com.seetouch.app` |
| minSdk / targetSdk | 30（Android 11）/ 36 |
| compileSdk | 36，minor API 1 |
| AGP / Gradle wrapper | 9.2.1 / 9.4.1 |
| Chaquopy / Python | 17.0.0 / 3.12 |
| ABI | release 仅 arm64-v8a；debug 为 arm64-v8a + x86_64（模拟器/BT 冒烟） |
| App versionName / versionCode | 1.7.2 / 11；与 Python 包版本独立 |

PC 与 APK 的依赖安装方式不同。APK 固定 `openai==1.30.0`、`pydantic==1.10.22`、`httpx==0.27.2`，另装 Pillow 和 python-dotenv；没有安装 Gemini SDK。新安装默认使用 OpenAI 兼容接口，支持 Chat Completions 和 Responses。旧 SDK 没有 Responses resource 时，使用其认证 HTTP transport 请求 `/responses`，保留 Base URL 路径、认证及超时；安卓任务禁用自动重试，避免暂停后重发旧截图；不需要升级 APK 的 SDK。已有豆包设置继续使用原后端。

## 下载与安装

[下载 SeeTouch 1.7.2 APK](https://www.pgyer.com/seetouch) · [安装页二维码](https://www.pgyer.com/app/qrcode/seetouch)（国内直连，免代理）

这是体积压缩版（R8 + 仅 arm64-v8a，正式签名）。原版 Debug 签名包（含 x86_64、约 118 MB、GitHub 托管）见[仓库根目录 README](../README.md#下载与安装)的“原版”一行；两个渠道签名不同，不能互相覆盖升级。

版本 1.7.2 / versionCode 11；Android 11+，仅 arm64-v8a，约 27 MB。此安装包使用正式签名（非 Debug 签名），release 构建开启 R8 与资源收缩。允许当前下载来源安装应用后，按下方“独立 App 使用”启用无障碍并配置自己的模型服务。覆盖安装需包名和签名相同；Debug 签名安装包不能直接覆盖，需先卸载。

2026-11-17 本地核验：`scripts/release_artifacts.py verify --variant release --require-release --tag v1.7.2` 通过；`minSdk 30 / targetSdk 36`、`debuggable=false`、单 arm64 ABI、ZIP 完整性、APK v2 签名与包内 Python 模块来源一致，体积 28,383,720 字节（27.1 MiB）。R8 出货配置的 1.7.1 构建已在 API 34 x86_64 模拟器跑通 `PythonSelfTestActivity`（`all_ok: true`），并在 Android 11 真机上完成安装、引导和端到端任务回归；1.7.2 在此基础上只增加上游 runner 修复。

## 从源码编译与安装

以下为开发者从源码构建与安装的方法。

使用 Android Studio 或配置好的 JDK/Android SDK，安装匹配的 SDK Platform（36.1）。`android/local.properties` 中的 `sdk.dir` 是本机配置，不提交。Java 源兼容性 11 不等于 Gradle 运行时 JDK 要求；可使用 Android Studio 配套 JDK，并以实际 Gradle 诊断为准。

Windows PowerShell（仓库根目录）：

```powershell
cd android
.\gradlew.bat assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

macOS / Linux 对应命令为 `./gradlew assembleDebug`。首次构建需要下载依赖。APK 大小随构建配置变化。若 Windows 中文路径下的 JVM 测试报告 ClassNotFoundException，可将相同源码复制到英文路径后运行 `testDebugUnitTest assembleDebug lintDebug`，并核对源码哈希。

1.5.1 本轮核对（2026-10-20）：用户堆栈中的首步失败位于浮窗移除等待，尚未调用系统截图。新增 2 项调度/超时回归，Android JVM 共 **39 passed**；两套 SDK 的 Python 全量测试各 **209 passed**。完整计时一轮（含构建、Lint）为 **234.69 秒**；随后将事件节点扫描移到后台后复测受影响的安卓部分，用时 **85.77 秒**。最终 APK 为 1.5.1 / versionCode 7，69,627,184 字节，双 ABI、ZIP 完整性及 v2 签名通过，签名与 1.5 一致，141 个构建输入文件哈希一致。Lint 0 errors / 39 warnings。本轮未连接手机，发生问题设备上的修复效果仍待覆盖安装后复验。

1.5 本轮核对（2026-10-20）：Python 在两套 SDK 环境各 **209 passed**，JVM **37 passed**，APK 构建及 Lint 通过（0 errors / 39 warnings）。最终验证阶段分别为 Python Android SDK 29.65 秒、Python PC SDK 30.73 秒、安卓单测强制重跑 + APK + Lint 73.08 秒，合计 **133.46 秒**，低于 5 分钟预算。使用 `testDebugUnitTest --rerun` 只强制重跑测试，不重装全部构建依赖。APK 为 **1.5 / versionCode 6**、69,896,328 字节；139 个构建输入文件哈希一致，记忆 Python 模块及界面已打包，两个 ABI、ZIP 完整性和 v2 签名已核对，签名证书与上一版一致。尚无本轮真机或真实模型服务验证。

代码基线 `ec78e8d` 随附的 2026-10-19 验证记录：英文路径中的构建副本与工作树代码/配置哈希一致，`testDebugUnitTest` 为 **37 passed**，`assembleDebug` 成功。1.4 / versionCode 5 的 Debug APK 为 69,616,864 字节，包含两个 ABI；结果处理等 Python 模块已打包，APK v2 签名验证通过。仓库 Python 测试在 `openai==1.30.0` 与 `1.66.0` 下各 **201 passed**；`lintDebug` 通过，0 errors / 39 warnings（版本、风格、无障碍提示和国际化建议）。未调用真实模型服务或进行真机回归。

测试只补关键回归；本机依赖已备齐时，连续运行两套 Python 全量测试与强制重跑的 Android JVM suite，共 **183.91 秒（约 3 分 4 秒）**，低于 5 分钟预算。其中两轮 Python 各约 28 秒，Gradle 含依赖任务重跑约 127 秒；首次下载依赖的准备时间不作为 suite 耗时承诺。复现命令为对应 SDK 环境中的 `python -m pytest tests -q`，以及英文路径 Android 工程中的 `gradlew.bat --offline --no-daemon testDebugUnitTest --rerun-tasks`；APK 与 Lint 另用 `assembleDebug lintDebug` 验证。

## 独立 App 使用

任务历史入口在主页右上角“历史”。支持应用、关键词、状态和日期筛选、分页、详情、带动作标注的逐步/自动回放、评价、含离线 HTML 的 ZIP 另存/分享及单条删除。“截图保留设置”默认 7 天，范围 1～30 天；只清超期图片，任务文字保留，运行和结果保存中的任务受保护。导出默认不带截图。详情见[任务历史说明](../docs/member-d-history.md)。

1. 安装 APK，在系统设置中启用 SeeTouch 无障碍服务。
2. 在设置页填写 API Key、Base URL 和支持图片输入的模型 ID；Key 默认隐藏，可切换显示。Base URL 保留服务商要求的路径前缀，去掉末尾的 `/chat/completions` 或 `/responses`。OpenAI 模型 ID 必填；豆包留空使用原默认模型。
3. 可点击“测试连接”，发送内置示例图和固定问题，显示响应耗时或故障分类；使用当前填写的配置，不会保存配置或截取手机屏幕。按服务商说明选择 Chat Completions 或 Responses；失败后不会自动切换协议。高级设置中可选思考强度、请求超时（5–600 秒）和最大步数（1–200）；模型默认不发送思考参数。两种后端分别保存凭据，原豆包 thinking 选择继续有效。
4. 回任务页输入指令并开始，此入口先回桌面；也可点悬浮球输入文字、使用系统语音或选最近指令，从当前应用开始。悬浮球可拖动、贴边、在设置关闭。执行进度窗显示当前步骤、观察/思考/执行阶段和操作摘要；拖动标题移动，点“最近5步”展开记录。
5. App、浮窗和通知栏均可暂停、继续或终止。继续前重新截图；暂停期间返回的模型结果保留但不执行。设备进入非交互状态（通常是息屏）时，正在执行的任务自动暂停，并显示“屏幕已关闭，任务已暂停”；重新亮屏不会自动继续，需手动点击继续。息屏期间启动的任务保持暂停，继续入口和追问回答也不能放行新的自动操作；已在等待回答、人工接管或手动暂停的任务保留原状态和原因。登录、密码、验证码等页面会请求人工接管，也可主动点“我来操作”；完成后点“我已完成，继续”。追问支持选项、文字和系统语音，语音只填草稿，5 分钟未回答自动暂停。首次使用通知控制需允许通知权限。
6. 命中敏感动作规则时，App 或浮窗展示截图、目标标注、操作说明、可能后果和倒计时；只有点“允许本次”才放行。默认焦点为“拒绝”，默认 60 秒未确认拒绝，可在设置改为 10–600 秒。任务结束后浮窗 6 秒自动关闭；独立的结束通知保留，点击打开对应结果卡片。
7. 结果卡片包含状态、原因与建议、步数、耗时、模型输入/输出用量；服务商未返回扣费额度时明确提示以账单为准。查询答案可打开对应步骤截图。可保存、修改本地评价；可在设置开启结果 TTS，默认关闭。通知仅显示指令摘要与状态，不展示截图、模型界面摘要、追问内容或答案；锁屏隐藏指令。

敏感操作识别依赖关键词，不能保证覆盖所有风险动作。界面显示完成也需结合实际手机状态。OpenAI 请求失败、空文本或输出不完整会中止任务并记录失败；模型输出格式解析失败先等待后重试。豆包 API 异常同样中止并记录失败。交互细节、日志及验收范围见 [Android 交互说明](../docs/android-interactions.md)。

## 执行进度浮窗

设置中新增“记忆与经验”入口，支持偏好与操作经验的增删改查、停用、清空及独立开关。任务完成时在同一个模型结束响应中总结经验，下次按相关性加载；失败不积累成功路径，差评暂停相关经验复用。个人偏好只建议，经用户确认才加入记忆库。详情见[记忆与经验说明](../docs/memory-and-learning.md)。

浮窗由已连接的无障碍服务管理，使用 Android 的 [TYPE_ACCESSIBILITY_OVERLAY](https://developer.android.com/reference/android/view/WindowManager.LayoutParams#TYPE_ACCESSIBILITY_OVERLAY)，不需要额外申请“显示在其他应用上层”权限。浮窗平时不抢输入焦点；确认时默认聚焦拒绝，追问时允许输入文字。内容区域可滚动，控制按钮固定，按可用屏幕和键盘高度限制窗口；回答后收起键盘、退回目标页面并恢复。窗口以外的区域照常操作；无障碍服务销毁时清理窗口和状态订阅。

Python Runner 的事件通过可选阶段回调送入 `TaskController` 的 StateFlow，App 和浮窗共用状态。步数上限是执行预算，不能当成已完成百分比，因此显示“第 N 步”和“最多 N 步”。进度回调异常不会改变执行结果。

[Android 截图 API 文档](https://developer.android.com/reference/android/accessibilityservice/AccessibilityService#takeScreenshot(int,java.util.concurrent.Executor,android.accessibilityservice.AccessibilityService.TakeScreenshotCallback))说明，显示屏截图可能包含无障碍浮层。1.5.1 在主线程一次移除悬浮球与进度窗，等待主线程定时回调 80 毫秒后再执行截图、手势或输入，结束或异常后恢复当前应显示的窗口。等待不再依赖应用的帧回调，避免原 `FloatingTaskEntry.withoutOverlay` 超时报 `Check failed`。主线程两秒仍不能完成移除时安全中止，迟到回调不会隐藏窗口或执行动作；新进度也不能在截图期间重新创建窗口。相关调度与异常恢复有离线回归，实际手机合成效果仍需安装 APK 后复验。

1.5.1 同时将无障碍事件中的节点扫描移到后台，并合并并发扫描，避免主线程遍历远端节点拖延浮窗移除或截图回调。实际设备操作前仍执行敏感页面与任务控制版本检查。

## helper 应用索引

安装同一个 APK 后，从仓库根目录运行：

```bash
python scripts/pull_applist.py
python scripts/pull_applist.py --channel logcat
```

默认输出 `applist.json` 并同步 `~/.seetouch/applist.json`。文件通道采用 `.tmp → rename → .done`；PC 生成 request_id，只接受本次请求对应的完成标记。

Android 导出器在文件写入失败时会尝试 logcat；PC 脚本的文件通道失败不会自动解码 logcat，需要用 `--channel logcat` 重新运行。当前 logcat 协议未携带 request_id，读取已有日志时需避免并发导出和陈旧数据混淆。

logcat tag：`SEETOUCH_APPLIST`；协议：

```text
BEGIN <总块数>
CHUNK <序号>/<总块数> <base64 分块>
END <payload 字节数>
```

`schema_version=1` 的 JSON 包含生成时间、设备信息、应用 label/package/activity/version 和安装时间。它是设备清单，base64 不是加密，不应公开上传。

## OPEN 与源码入口

OPEN 按应用显示名查找并启动应用；无法匹配时反馈候选或通过屏幕查找。索引来自 `DeviceBridge.launchableApps()`，实现细节见 [技术决策](../memory/technical_decisions.md)。旧静态表及 L1.5 方案已被替换。

- `app/src/main/java/com/seetouch/app/device/`：无障碍服务。
- `bridge/DeviceBridge.kt`：Python/Kotlin 接口（相对于上述 app Kotlin 包）。
- `task/`：任务状态、确认等待和前台 Service。
- `ui/`、`settings/`：Compose 界面和配置存储。
- `appindex/`、`export/`、`helper/`：应用索引及导出。
- `app/src/main/python/seetouchapp/task_entry.py`：Runner 组装和执行。
- `seetouch/device/android_native/`（仓库根）：原生设备适配器。

## 诊断与当前隐私限制

Python 自检入口：

```bash
adb shell am start -n com.seetouch.app/.diag.PythonSelfTestActivity
```

`diag.TaskRunActivity` 另有无 UI 任务入口，通过 Intent extras 接收配置，没有确认回调时拒绝敏感动作。不要把真实 key 粘贴进可保存的 shell 命令或共享日志，日常使用优先通过 App 设置输入。

当前 key 使用应用私有的普通 SharedPreferences，未接入应用层加密。manifest 保留备份能力，但旧版备份规则及新版云备份、设备迁移规则均已排除 `seetouch_settings.xml`，并保留任务记录排除；正常重启不影响配置，系统备份恢复后须重新引导和配置服务。这不清除既有备份，也不阻止 root/调试读取。诊断和应用索引导出 Activity 仍为 exported，未通过自定义权限限制为仅 ADB 使用，属于其他待加固项。详见 [API Key 加固说明](../docs/api-key-hardening.md)及 [历史隐私审计](../docs/privacy-audit.md)。

早期模拟器闭环和本地 APK 构建记录见 [开发历程](../memory/development_history.md)；当前 Android 真机回归状态仍未在本轮核验。
