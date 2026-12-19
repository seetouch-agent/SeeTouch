# r10 候选包验证记录

2026-12-09 补充 [#99](/tj-cs10102302-sw/g06/seetouch/-/issues/99)、[#107](/tj-cs10102302-sw/g06/seetouch/-/issues/107)、[#108](/tj-cs10102302-sw/g06/seetouch/-/issues/108) 和过程汇总 [#100](/tj-cs10102302-sw/g06/seetouch/-/issues/100) 的实现与验证证据。版本为 `1.8.0-qa.90.99.r10`，versionCode 为 `20`。

APK SHA-256 为 `9f0d097aabad5481a5a264a621e0933d285f9cc812069b171cd07d3370c3a33f`。245 项原始构建输入、APK 内 192 项来源记录与当前源码全部匹配。

[下载本轮候选 APK](/api/v4/projects/1650/packages/generic/seetouch-qa-r10/1.8.0-qa.90.99.r10/SeeTouch-1.8.0-qa.90.99.r10-debug.apk) · [软件包记录与服务器校验值](/tj-cs10102302-sw/g06/seetouch/-/packages/106)

| 文件 | 内容 |
| --- | --- |
| [verification.json](verification.json) | APK 标识、来源数量、JVM 和静态检查回执 |
| [packaged-fixes.json](packaged-fixes.json) | APK 内模块来源及 16 项受控测试、两种提示请求检查 |
| [checkpoint-label.json](checkpoint-label.json) | 检查点标签脱敏和任务标识回归 |
| [approval-replay.jsonl](approval-replay.jsonl) | 六项 OPEN/CLICK 批准复用回归 |
| [build-inputs.json](build-inputs.json) | 245 项构建输入及 SHA-256 |
| [build-provenance.json](build-provenance.json) | 从 APK 直接读取的 192 项来源记录 |
| [r10-build-inputs.zip](r10-build-inputs.zip) | 245 项原始输入，以仓库相对路径保存 |
| [source-inputs.json](source-inputs.json) | 输入 ZIP 的哈希、成员大小和逐项 SHA-256 |
| [source-change-manifest.json](source-change-manifest.json) | 相比 r9 的 12 项变化及问题归属 |
| [source-note.md](source-note.md) | 实现、提交组织及验证边界说明 |
| [native-initial-failures/emulator.json](native-initial-failures/emulator.json) | 首轮九项设备专项全部失败，原始逐项日志保留在同目录 |
| [native-rebound/emulator.json](native-rebound/emulator.json) | 恢复环境后同一 APK 的九项设备专项全部通过，九份逐项日志保留在同目录 |
| [phase-result.json](phase-result.json) | 两轮设备结果、同包核对和真实任务尚未验收的阶段状态 |

原始输入 ZIP SHA-256 为 `efe47c336dda7ac3bcdfcd05363b6df506b19633816c9e37939e63fea87b7d20`，归档校验正常，共 245 项。源文件原有的实现说明和引用保留在原始输入中。

当前构建、来源核对和包内受控回归通过。首轮设备专项九项全部失败，错误发生在窗口及服务准备阶段，包括 `fixture must be foreground`、`root=null` 和 `fixture window not ready`，测试未进入相应业务断言。该轮全部原始文件保持不变。

恢复环境后，同一 APK 在 Android 14（API 34）上复测九项全部通过，九份日志逐项有实际成功回执。两轮 APK 哈希相同，修复代码和安装包均未因这次复跑改变。

`phase-result.json` 冻结此阶段。在该快照时，API 36 模拟器上的真实在线任务尚无任务记录和回执，尚未开始实际验收。B 站到微信任务没有完整送达通过结论，构建和受控专项通过只覆盖各自范围。
