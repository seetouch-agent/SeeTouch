# r9 候选包验证记录

2026-12-09 补充本轮实现和验证证据，关联 [#102](../../../-/issues/102)、[#96](../../../-/issues/96) 和 [#67](../../../-/issues/67)。候选版本为 `1.8.0-qa.90.99.r9`，versionCode 为 `19`。

主 APK SHA-256 为 `2630e82b8db18e64a3f86e7bf33d88f3314367716f9eea8c8c430b9bf49b77e7`。当前源码与原始 245 项构建输入逐字节一致，APK 内 192 项来源记录也全部匹配。

| 文件 | 内容 |
| --- | --- |
| [verification.json](verification.json) | APK 版本、签名、哈希、构建来源数量及静态检查回执 |
| [emulator.json](emulator.json) | 同包在 Android 14 模拟器上的九项合并专项，九项通过 |
| [checkpoint-label.json](checkpoint-label.json) | Settings 标签、检查点保存、单字符敏感值和任务标识回归 |
| [approval-replay.jsonl](approval-replay.jsonl) | OPEN 和 CLICK 在原样、改措辞、界面变化三类条件下的六项批准复用回归 |
| [build-inputs.json](build-inputs.json) | 原始 245 项构建输入及 SHA-256 |
| [build-provenance.json](build-provenance.json) | 从该 APK 直接读取的原始 192 项来源记录 |
| [r9-build-inputs.zip](r9-build-inputs.zip) | 245 项原始构建输入，以仓库相对路径保存 |
| [source-inputs.json](source-inputs.json) | 输入 ZIP 哈希、成员数量及逐成员大小和 SHA-256 |
| [source-change-manifest.json](source-change-manifest.json) | 相比 r8 的 14 项变更及其问题分组 |
| [source-note.md](source-note.md) | 窗口一致性、冷启动、hint 输入区分和提交组织说明 |
| [real-task-stage.json](real-task-stage.json) | B 站到微信真实任务在第 14 步时冻结的阶段快照 |

输入 ZIP SHA-256 为 `07cc3c641e24727aa154e63fa518ba15fb6788079c844291d0d75668ddafc476`，归档校验正常，成员 245 项。源文件原有的实现说明和引用保留在原始输入中。

## 当前结论

#102 已新增扫描窗口身份核对、过期窗口重新检查、与批准目标和控制状态绑定的冷启动等待及回归。#96 已新增占位提示和真实输入值的区分，提示已聚焦搜索框直接使用完整 TYPE 替换，相关接口和测试一并更新。构建、来源核对、九项模拟器专项、六项批准复用回归及检查点专项已通过。静态检查回执为 JVM 163 项、零失败、零错误、一项跳过，Lint 50 个警告、零错误。

#67 的确认规则代码 `seetouch/safety/guard.py` 在 r8 与 r9 之间没有变化。输入引导改善可关联该现场，本轮尚无独立确认规则修复结论。

B 站到微信的真实在线任务仍未完成。阶段快照记录本次首次 OPEN 成功，第 3 步出现两次理由为“需要用户在目标应用完成登录”的接管，随后运行推进至第 14 步。游客页上的登录接管现象仍需继续核对，快照不包含微信端发送及整个任务的验收结论。这份快照固定记录当时状态，后续任务变化另附记录。
