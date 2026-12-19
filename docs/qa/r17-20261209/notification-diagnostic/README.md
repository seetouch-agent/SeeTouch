# r17 原生通知专项诊断：两轮实际失败

本目录完整归档两轮已经执行的失败。归档已完成，专项测试没有通过。根因仍未知。本阶段不代表 r17 整包或真实 DeepSeek 跨应用任务通过。

| 执行目录 | 原生日志耗时 | 实际结果 |
| --- | --- | --- |
| notification-test-only | 20.39 秒 | 1 项执行、1 项失败，测试源第 255 行 |
| notification-shade-observation | 18.914 秒 | 1 项执行、1 项失败，同一断言 |

两个原始回执都绑定 App `d9bc923610b500ef9fccdbec5c0a6a14f9cc37ef4dcbd690e18de36acdbb8732` 与后补测试 APK `b554efe5b4450a464445a60beb787e903cc4e1a70ae1a86b87e16989d50e35cb`。后补测试源是 `d296fff0d9001ea20c8e01f8daaaa9d7fe329fe9c043169d2882ef8e99a6ff27`。主 App 原构建记录中的测试源仍为 `5db899384c3c65444ec71b7ef0ba577d3232118d9dac423acab74fcc8af02cff`，当时测试 APK 为 `6af542e5abd833c10e7d0725b0580d7780f2523ecc146b8e1f70b03e737a7a8c`。后补构建只运行 `:app:assembleDebugAndroidTest`，未重打主 App。231 项非 instrumentation 输入一致。

## 这两轮已经证明什么

依据 [诊断测试源码](source/diagnostic-NativePendingConfirmationInstrumentedTest.kt) 的顺序执行路径，两轮都走过第 255 行以前的断言：

- 自己点击审批按钮的自动化尝试被拒绝，第一张确认仍有效且夹具点击计数为 0。
- 当前真实浮窗按钮批准后，第一张确认释放，独立的第二张确认出现，夹具点击计数为 1。
- 第一次批准后的首个生产截图在指定顶部裁剪区的变化比例为 0.0。这是一个时点、一个裁剪区的结果。
- 第二次确认的新通知操作已发布，新的允许 PendingIntent 与旧的不同。
- 发送旧“允许”和旧“终止”后，第二张确认 id 未变，夹具点击计数仍为 1。测试允许捕获 PendingIntent 已取消异常，未区分取消与服务端拒绝的具体分支。

失败点是：发出展开通知栏命令后，15 秒内读不到 SystemUI 包下“可见、文本完全等于预期标题”的节点。失败前已断言新通知操作发布，不能据此写成“通知没有发布”。失败元数据仍是 `second_requested`、`pending=2`、worker active、RUNNING。日志 `clicks=-1` 是读不到夹具计数控件时的回退值，不是负点击次数。

当前通知的“拒绝”、USER_DENIED 结束、最后一次点击计数和 `second_denied` 都没有执行到。两轮恢复回执均记录 restored=true，恢复原本未配置的无障碍状态。

## 尚未确定的原因

测试的读取条件要求 SystemUI 包根、精确标题和 isVisibleToUser。生产代码在确认期间把进度和确认通知放入同一静音分组，同时保留可聚焦的无障碍审批浮窗。这些可用于区分“实际显示问题”和“观察条件问题”，目前均未证实为根因。

这两轮没有保存真实通知栏图、完整 SystemUI 节点树、失败时通知转储或展开命令实际效果。后来另有 notification-shade-window 执行及图片，不属于本次两轮现场，不能倒填。此前 r16 第 210 行合取断言的失败也保持独立，后补测试重新取得按钮不等于证明旧坐标就是原根因。

本专项通过注入固定流程，直接调用生产确认回调、截图、手势和前台通知服务。没有调用 DeepSeek，也没有覆盖 Runner/Guard 的审批缓存路径。

## 文件入口与完整性

- [实际执行与结果](execution-status.json)、[逐检查边界](phase-results.json)、[包与源码关系](package-source-binding.json)。
- [第一轮原始回执](actual-failures/notification-test-only/emulator.json)、[第二轮原始回执](actual-failures/notification-shade-observation/emulator.json)，同目录保存原 instrument 日志、binding 和 restoration。
- [构建回执](build-only/verification.json)、[真实构建任务](build-only/build-run.json)、[源码改动](source-diagnostic.diff)。生产相关源已和主 App 构建输入核对后单独保留。
- [最初等待状态](initial-awaiting-execution/execution-status.json) 原字节与最初捕获清单保留，后来的真实执行没有抹掉先前状态。
- [来源及捕获时间](capture-manifest.json) 记录源文件修改时间与本次留存时间，时间不冒充单次命令的精确起止。
- `raw-json-bytes.zip` 保留捕获 JSON 的原始字节，`raw-json-members.json` 列出成员大小和哈希，`publication-integrity.json` 核对本阶段其他全部文件。日志直接以原始字节留存，包括原有换行。

[运行包装器状态](harness-source-status.json) 记录：原包装器已在 13:06:40Z 冻结，当前工作副本在两轮结果落盘后又有修改。运行回执绑定 App 和测试 APK 哈希，未单独导出执行时 Python 源码哈希，不能把后来的包装器替换为前两次原件。
