# 成员 E：Android 中断与恢复

本次在当前主线 `4255ee65` 的独立工作副本实现，生产版本由根任务统一管理。范围是 Android 代码、离线/JVM 验证及隔离模拟器验证；不把这些结果称为两品牌真机或正式模型验收。

## 用户可见行为

- 前台任务服务监测屏幕关闭/锁定、通话、网络、电量和用户切换。低电量阈值为未充电且电量不高于 15%。无障碍连接连续三次不可用时暂停；服务解绑/销毁会立即暂停。
- 系统广播、网络回调及电话回调负责及时通知，另有每秒轮询检查。暂停立即使原生派发门失效；已经开始的单个手势无法撤回。条件恢复只清除阻塞，不自动继续。用户继续后必须重新观察。
- 用户切换使用当前用户的公开 `USER_BACKGROUND`/`USER_FOREGROUND` 广播，不依赖非公开 `ACTION_USER_SWITCHED` SDK 常量；不跨用户读取状态。
- 电话监听在 API 30 使用 `PhoneStateListener`，API 31+ 使用 `TelephonyCallback.CallStateListener`。权限中心请求 `READ_PHONE_STATE`；不读取号码、通话记录或录音。没有电话功能或未授权的设备会明确显示能力限制，可手动暂停；已知通话窗口另有拦截。
- 已知闹钟响铃、通话、系统崩溃/无响应窗口暂停自动操作；普通合法跨应用导航继续允许。闹钟窗口识别覆盖已知类名，不承诺所有厂商/第三方闹钟；未知或敏感屏幕仍复用 C 的安全门。
- 暂停卡与通知给出原因和修复方法。无障碍失效提供系统设置入口，服务重连后仍需用户点击继续。
- 等待敏感操作确认时，最终原生派发锁直接拒绝设备操作，即使控制模式仍为 RUNNING、revision 没变、悬浮层已暂时移除，也不能点击或截图。有效批准清除当前 pending 后允许本次动作继续；旧确认编号和超时批准不能授权新动作。
- 重复敏感动作的 `repeat_warning` 保留到确认卡和悬浮窗的实际显示文本；只有重复标志、没有文案时也给出明确提醒。通知使用固定的重复操作提醒，不复制任意模型文本。
- 模型认证/额度问题不把修改后的设置静默注入旧请求。暂停卡可“保存恢复点并结束当前执行”，将该执行阶段记为 `INTERRUPTED`，然后从恢复页使用当前配置创建新阶段。
- 首页提示可恢复任务；“中断任务恢复”入口要求再次确认目标。原任务及其步骤历史保留，新任务有新的任务标识和执行 epoch。历史仅作上下文，不恢复旧模型候选动作、确认授权或等待者。对可能已经派发的动作，先核对当前状态，不直接重放。
- 未配置模型或未开启无障碍时阻止开始真实任务。原先固定四步、伪造成功的前端演示已移除。

## 与现有模块的合同

`TaskController` 是 Android 控制权威。系统异常与 Python `recovery_pause` 回调同步转换为暂停；控制 revision 变化使过期预测失效。仍复用 `DeviceBridge`/`SeeTouchAccessibilityService` 的屏幕安全检查、密码保护及最终派发门。`DeviceBridge.recoveryStatus()` 为 Python 提供无障碍连接的明确分类；无法判断屏幕安全时继续关闭自动执行。

Python 桥通过 `config.resume_from` 调用 `Runner.start(task, resume_from=...)`。恢复列表来自 `core.recovery.list_resume_checkpoints`，排除当前活动任务和等待保存的任务。检查点位于 `runs/<task_id>/checkpoint.json`，不保存模型配置、密钥或历史授权。Android 恢复时重新读取当前设置；用户可补充已被脱敏的任务目标。实际检查点、逐步持久化、敏感动作去重和新 epoch 由 Python core 实现。

任务意图、Session 与 epoch 在初始 HOME 或控制等待之前持久化，覆盖无障碍在 UI 检查后掉线的启动竞态。初始导航失败会保存暂停点；用户继续后重新观察，不机械重放可能已经下发的 HOME。启动提示复用 D 的受保护历史同步，将孤立的运行记录标为 `INTERRUPTED` 后再列出恢复点。

`restart_requested` 是显式重配信号，区别于用户终止。Python 将停止事件转为中断事件并保存 `INTERRUPTED`，Android 结果序列化保留该状态。正常终止仍为 `STOPPED`，不会变成可恢复任务。历史浏览/图片回放始终不会启动设备动作。

截图与标记使用同一个 `ScreenshotViewport` 计算缩放和留白。离线测试覆盖 720×1280、1080×1920、1440×2560、1920×1080，以及竖屏/横屏容器，检查中心、边界、宽高比和旋转后留白。

## 验证入口与证明边界

已实际完成 Android 恢复列表/启动桥测试 5 项，并与既有进度桥回归合跑，17 项通过。证据为工作副本外 `evidence/android-recovery/recovery-bridge-final-junit.xml`；早期仅列表 3 项的记录保留为历史。复现：在本副本 `source` 工作目录，以已配置的 Python 测试环境运行：

```powershell
$env:PYTHONPATH=(Get-Location).Path
python -B -m pytest android/app/src/test/python/test_recovery_entry.py tests/unit/test_android_progress.py -q -p no:cacheprovider --basetemp ../evidence/android-recovery/pytest-temp-new
```

检查点读写失败不能伪装为执行成功；列表桥本身不启动 Runner。JVM 新增恢复策略、恢复结果序列化、安全通知、截图几何及应用索引导出合同测试。构建和覆盖率证据由根任务统一运行并记录，不能把测试源码计数或设备测试 APK 编译成功称为测试通过。

覆盖率范围在 `android/app/build.gradle.kts` 明确分类：26 份核心业务源，包括设置、任务结果存储、隐私、确认、历史、悬浮层策略与 `ScreenshotViewport`；29 份 Android 生命周期/UI/设备桥源单独报告。核心源中的真实顶层类和文件函数自动解析，逐项校验编译产物，任何未分类新源或单项无匹配都会失败。核心 JVM 行覆盖率门槛为 70%；生命周期报告包含可用的模拟器覆盖数据，不能用 JVM 分母掩盖 Android 路径未执行。

`build09` 实际运行结果：20 个 JVM suite、88 项测试，87 通过、1 项因 Windows 符号链接权限跳过，失败/错误均为 0。51 个核心声明类型全部解析到编译产物，JaCoCo 实际统计 72 个类、709/892 行，行覆盖率 **79.48%**，70% 门通过。证据为 `evidence/android-recovery/build09-verification.json`、`coverage-scope-build09.tsv` 和构建日志。该阶段生命周期覆盖仍为 0/3003 行，因为尚未合并设备 `.ec`，不能据此宣称 Android 生命周期已覆盖。后续只读电话回调观测字段位于单独生命周期范围。

`build13` 包含等待确认的最终原生门、重复提醒显示和持续页面加载失败文案。全量 JVM 为 91 项，90 通过、1 项符号链接能力跳过，0 失败/错误；核心为 **725/903 行＝80.29%**，70% 门通过。证据 `evidence/android-recovery/build13-green-verification.json`。JVM新增测试从真实 Guard 请求字段经过 `PendingConfirmation` 到 Compose 使用的 message、悬浮层使用的共享 display 文本及安全通知，校验重复提醒没有丢失。

初版 `android-pending-red01.log` 曾在观察到 pending 后记录一次原生点击；它没有在同一 owner 锁内确认派发时 pending 仍存在，不能排除后台扫描中断任务后走非 active 诊断路径，所以只保留为混合时序证据，不称为严格正对照。`green13` 的三项原生失败进一步暴露：自家聚焦确认 UI 会被异步扫描误当作目标敏感页，取消确认，超时测试提前得到 interrupted。该失败也保留，不写成通过。

后续修复使确认期间不启动或回报后台敏感页扫描，自家聚焦 UI 不被当作目标页；有效批准后原生派发仍强制进行原有 C 安全检查。精化 fixture 在真实 `TaskController.control` 同一锁内检查 active、workerActive、当前 pending 编号与 revision，再调用真实 `DeviceBridge.click`，并核实 pending 未在派发时消失，防止靠陈旧状态或诊断路径得出结论。设备回归另覆盖有效批准继续、旧编号不能释放下一确认，以及真实30秒超时。精化 green 与可选严格反事实对照的实际结果由根任务分别保存，不能用编译成功代替。

模拟器故障 fixture 为 `SystemRecoveryInstrumentedTest`，限制在模拟器运行，使用确定性 Python 控制探针，无真实模型/API调用。它验证统一中断门阻止原生截图、条件恢复不自动执行、实际屏幕关闭/唤醒及重配中断状态；控制探针不等同于完整真实模型任务。既有密码保护仪器测试仍走实际 AccessibilityService→DeviceBridge→Python Runner。

fixture 只允许 `ranchu`/`goldfish` 且具有 SDK 模型/指纹标记的模拟器，判断忽略大小写。另有真实 `svc` 网络断开/恢复、`dumpsys battery` 低电量广播、无障碍解绑/重连三项测试，清理阶段恢复相应模拟器设置。电话探针为单独 opt-in：默认有说明地跳过，不把跳过计为通过；用 `phone_fault=true` 开启，先在隔离模拟器授予通话状态权限。探针等待实际回调（只观测 call state，不记录号码）并输出 `PHONE_READY`、`PHONE_PAUSED`、`PHONE_CONTINUED` 日志，供根任务依次注入和取消纯模拟来电。

根任务负责唯一的隔离 ADB 5038 / emulator-5580，安装应用与测试 APK 后执行指定类：

```powershell
adb -P 5038 -s emulator-5580 shell am instrument -w -e class com.seetouch.app.SystemRecoveryInstrumentedTest com.seetouch.app.test/androidx.test.runner.AndroidJUnitRunner
```

电话单测使用 `-e class com.seetouch.app.SystemRecoveryInstrumentedTest#optInRealTelephonyCallbackPausesAndRequiresContinueAfterTheHostCancelsTheCall -e phone_fault true`。根任务看到 `PHONE_READY` 后执行 `adb -P 5038 -s emulator-5580 emu gsm call 5550199`，看到 `PHONE_PAUSED` 后用同一隔离设备执行 `emu gsm cancel 5550199`。每次等待有 60 秒上限。覆盖率文件使用应用内部 files 目录并通过 `run-as` 导出，避免共享存储写入失败；只以实际收到的 `.ec` 更新生命周期报告。

跨 Android 进程 fixture 为 `ProcessDeathRecoveryInstrumentedTest`，两个阶段均默认跳过。使用 `process_phase=seed` 运行 `seedActiveCheckpointBeforeHostForceStop` 后，真实 Session 保持 ACTIVE/RUNNING 并输出 `PROCESS_SEED_READY`，默认等待最多60秒由主机强停；种子 instrumentation 因强停中断是预期，不计为通过。主机确认私有 marker 的 seed_pid 等于活动进程PID，再强停应用并重开 MainActivity，然后以 `process_phase=verify` 运行 `verifyCheckpointAfterHostForceStopAndMainActivityRestart`。

该验证检查不同Android PID和全新Python运行时、真实恢复入口列举、D启动协调标记 INTERRUPTED、原截图/日志哈希完整、新子任务/epoch、真实原生重新截图，以及旧批准不能放行新的敏感动作。模拟器 `process01` 已实际通过：seed PID4147被主机强停，MainActivity以PID4192重开，后续verify通过；证据 `android-process-host.json`、`android-process-verify01.log`。这是跨真实Android进程的合成任务恢复证明，未替代真实模型任务验收，也不与 active TaskController 的OS中断测试混为同一项。电话回调 `android-phone-callback01.log` 另有实际1项通过记录。

模拟器退出、仪器失败、缺少覆盖数据或覆盖门失败均保留证据并修复；不连接真实手机，不用 PC 环境成功替代 APK 内依赖兼容，也不将本轮排除的正式真实验收写成通过。
