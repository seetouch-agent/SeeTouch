# Android 非交互状态自动暂停

本功能是成员 E 的独立增量，开发基线为课程 GitLab `main` 的 `2620b0144c1e39417d0afa51a5dfdfc590e32f9d`。继续复用该基线中已有的 B 动作结果、C 交互安全和共享任务控制，不改变其作者归属。

## 使用行为

- 执行中的任务收到系统 `ACTION_SCREEN_OFF` 时，进入原有 `PAUSED` 状态；同代任务快速重新亮屏也不能抵消这次暂停。App、浮窗和通知显示固定原因：“屏幕已关闭，任务已暂停；亮屏后请手动继续”。原因沿用 `controlReason` 和既有控制事件记录。
- 任务启动后、进入 Python 执行前检查 `PowerManager.isInteractive`，覆盖启动前已息屏的情况。设备非交互时仍建立任务，但保持暂停，不派发新的自动操作。
- App、浮窗和通知共用的继续入口检查当前交互状态。息屏时提交追问答案仍可保存答案，但不会恢复执行。重新亮屏本身不改变任务状态，仍需通过现有继续入口恢复；恢复后的重新观察沿用原实现。
- 已手动暂停、等待回答、人工接管或停止的任务不被息屏事件覆盖状态和原因；已完成任务及其他任务的迟到事件不受影响。

`ACTION_SCREEN_OFF` 表示设备进入非交互状态，通常对应息屏，不等同于所有物理显示屏关闭或所有锁屏情形。只动态注册该广播，不监听亮屏后自动恢复。参见 [Android Intent 文档](https://developer.android.com/reference/android/content/Intent#ACTION_SCREEN_OFF) 和 [PowerManager 文档](https://developer.android.com/reference/android/os/PowerManager#isInteractive())。

## 接线与竞争条件

`TaskExecutionService` 在启动任务 worker 前注册 receiver，绑定该次任务的 generation，并在 worker 清理和服务销毁时注销。每任务的原子标记保留初始化前已收到的息屏事件，防止快速亮屏让启动检查漏掉它。generation 来自 `TaskController` 的生命周期计数，不能使用可能被 UI 重置的显示状态推算。

`TaskController` 在既有 `TaskControl` monitor 内核对活动状态、generation、UI worker 和结果状态。同代息屏事件要求暂停，即使送达时已经亮屏；旧代事件不影响后续任务，结果已经发布但 worker 尚未清理的窗口也不会改写终态。启动和原生派发前另行检查当前交互状态，覆盖启动前已息屏及广播延迟窗口，并继续复用状态／revision 屏障。

已经派发的单次手势允许结束；已发出的模型请求可返回，不能承诺撤回操作或在物理息屏瞬间零延迟停止。没有增加来电检测、自动恢复、进程重启恢复、数据库、持久化架构或 CI 配置。

## 验证与复现

本次新增 6 项 JVM 用例，针对任务隔离、终态窗口、暂停事件、派发屏障、重复事件、亮屏不自动恢复、同代息屏事件在快速亮屏后仍使旧决策失效、既有用户状态和通知固定文案。它们不等于 Android 广播实际交付、真实控制器电源接线或设备响应时延验证。

2026-10-27 本轮实际结果：

| 检查 | 结果 |
|---|---|
| `python -m pytest tests -q` | 401 passed，53.27 秒；既有 Gemini SDK 弃用警告 1 项 |
| `python -m ruff check seetouch`、`git diff --check` | 通过 |
| `:app:testDebugUnitTest` | 51 tests，0 failures、0 errors、0 skipped |
| `:app:compileDebugKotlin`、`:app:assembleDebug` | 通过，最终增量验证 17 秒（不含首次依赖准备） |

Windows 中文路径首次遇到仓库已记录的 `GradleWorkerMain` 类加载失败。本轮使用同一工作目录及工具／缓存的临时英文盘符映射后通过，没有改测试或编译逻辑；源码哈希一致。JDK 21、Gradle 9.4.1、SDK platform 36.1／Build Tools 36.0.0。

首次构建用临时 Gradle init 的 `androidComponents.finalizeDsl` 将本地 debug 的 `signingConfig` 设为 `null`，未修改跟踪的构建配置。未签名产物为 `app-debug-unsigned.apk`，69,756,724 字节，不能直接安装。

随后准备了隔离的 API 34 AOSP x86_64 模拟器，WHPX 加速实测可用；使用标准本地 debug 签名构建并安装同一源码（69,574,896 字节，SHA-256 `e9229d9ccf6df6e81cc9146e70d5cc712e53aba8aac6e1b42f5d3b64b1d1a829`）。未改生产签名，未提交 keystore，未覆盖用户手机或已有安装。

实际运行探针 `task_1793033633_c2d6cb` 由 App 原有任务按钮启动，模型替身仅监听宿主回环地址，返回确定性响应，不调用真实模型服务。先让旧 `OPEN Settings` 响应等待，再执行真实电源键息屏／亮屏：

- 系统广播历史确认实际发送 `ACTION_SCREEN_OFF`，App、浮窗及通知显示固定息屏暂停原因。
- 快速亮屏后保持暂停；记录中只有一次该原因的 `paused` 事件，直到点击 App 原有“继续”按钮才出现 `running` 事件。
- 恢复后保存 `step_001_retry_1.png` 并发出新的模型请求；执行 trace 只有新响应的 `WAIT`，没有旧的 `OPEN`，确认复用了重新观察及旧决策失效流程。
- 探针后来因替身重复返回 `WAIT` 触发原有 `stuck_loop` 保护，以未完成结束；这不是业务任务成功率结果。任务结束后再次息屏，既有结果未被改写，未重新变成暂停。

最初立即读取通知时系统仍处于 `Dozing` 过渡，通知尚未更新；随后依据真实广播历史、控制事件及 UI 核实最终状态，没有把第一次过早采样记作通过。此前第二任务辅助 UI 脚本未形成有效启动证据，该次尝试的记录保留，不算设备通过。

随后在同一 API 34 隔离模拟器、同一已安装 APK 上补充连续任务设备验证，未更改功能代码、重新构建或重复运行整套 Python／JVM 测试。辅助脚本改用唯一的 UI XML 文件，检查 dump 成功、任务页面及输入回读，并以新任务目录和模型请求确认实际启动：

- 第一任务 `task_1793035327_73ffd9` 由模型替身返回 `model_unable` 后终结，不作为业务任务成功。结束后真实息屏／亮屏，结果文件保持不变，未进入暂停。
- 在同一 App 进程启动第二任务 `task_1793035616_068d58`；启动前、第一任务结束后、第二任务运行时及终止后 PID 均为 `1329`，任务 ID 不同。
- 第二任务在等待被刻意阻塞的模型响应时收到真实息屏事件后暂停，亮屏后仍保持固定息屏暂停原因。此时未发生后续原生派发，验证了新一代任务的广播接线。
- 使用 App 原有“终止”入口结束第二任务，结果为 `user_stopped`。第一任务结果文件从结束到第二任务终止后均保持逐字节一致，SHA-256 为 `1c73d4c86d6ac63e4fbf432e84f3d3e2ac25ba65f099d6d2111c8d412c3aee81`。本地证据保存于本轮工作目录的 `device-followup-evidence/`。

仍未完成真机、所有 Android 版本、息屏启动／息屏继续及追问回答的设备复测，也没有正式量化响应时延。

在既有 Android SDK、JDK 与 Python 3.12 环境下，从仓库根目录运行：

```powershell
android\gradlew.bat -p android :app:testDebugUnitTest :app:assembleDebug --console=plain
```

设备验证应安装本次 APK 后，在无真实敏感内容的任务中检查：执行中息屏会暂停；亮屏后仍暂停；手动继续会重新观察；息屏时启动、继续和回答均不放行动作；任务完成后的事件不改写结果；连续启动第二个任务也能响应息屏。需要真正改变设备交互状态，不能用伪造广播替代。

MR 同步列出以上实际结果与剩余限制；未运行的设备测试不标记为通过。
