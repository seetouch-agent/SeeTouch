# r14 两次构建与受控回归

本目录保留 **首次编译失败、恢复 helper 后第二次成功** 的完整阶段关系，没有用后来的成功覆盖失败。r14 相对 r13 有十个修改文件，源码提交 `b65177be3fb6dd7744a4334ea1b53b3b32a1cfb9`，关联 #102 派发后 unknown 的当前完整重检与 HOME 点按冷启动观察、#99 批准浮层退出后的有界重检。实现和边界见 [source-note.md](source-note.md)。#110 正文仍不支持，真实跨应用卡片问题是否消失须另阶段验收。

第一次构建 exit 1，Gradle 3 分 29 秒，包装流程约 228.69 秒；`SeeTouchAccessibilityService.kt:501:21`、`:580:40` 均未解析 `liveHomeToken`。恢复原 nullable-token 包装 helper 后，第二次构建成功：Gradle 4 分钟、包装流程 256.31 秒，JVM 共 168 项，0 失败、0 错误、1 跳过，Lint 50 Warning。首轮输入清单、原回执哈希和完整脱敏日志见 [attempt-1-failed](attempt-1-failed/build-status.json)；日志只省略机器路径，源码相对路径、错误行列和堆栈保留。

首、二轮 246 项输入仅 Service 一项哈希不同，其余 245 项相同，见 [build-attempt-comparison.json](build-attempt-comparison.json)。首轮旧 scratch/source 当前已不可读，虽然旧回执的 scratchCleaned 字段为 false；本目录不冒充保有完整首轮源字节 ZIP。当前成功轮的 246 项构建原字节、192 项 APK 来源已逐项核对，零差异。APK 为 `1.8.0-qa.90.99.r14` / code 24，118207458 字节，SHA-256 `570e84350dd8049f42b95dfdd8e68236184cee68f4cec3199cc1274b7e6159a9`。

受控结果分别保留：针对性 JVM **17 项**、Python **70 项**原始日志通过；完整 Python stdout 为 **1307 passed、1 skipped、1 warning / 307.39 秒**，期间还恢复过 Kotlin helper，因此只作为 Python 阶段结果，不能掩盖首轮编译失败或替代第二轮 Kotlin 构建；成功 APK 内 **94 项**受控 Python 检查通过，未用设备或模型网络。85 个 Python 模块的载荷哈希、3 项原生来源与相关 DEX 符号独立静态核对。另有 6 项批准重放、5 项配置构造和 checkpoint 回执。JVM XML 中的 #90 窗口交接及两个新 HOME 点按用例也已单独核实。

API 34 同 APK 的标题持久化原生回归 **1/1 通过**，原件见 [native-title](native-title/result.json)。这验证继承的标题路径，不等于正文支持。本阶段没有新 HOME 确认仪器方法的实际执行回执，也没有真实任务“不再接管”、全自动完成或整包通过结论；测试代码、静态符号和局部回归不能替代真实 UI 结果。

#99 只在 `unavailable / overlay` 时等待 0.08、0.16、0.24、0.32 秒，最多四次；纯等待预算 0.8 秒，检查耗时另计。真实 `changed` 仍使批准失效。#102 对旧 pending unknown 先做新完整检查；已核默认 HOME 点按后，只对当前有界观察范围内的新 owner 重检，敏感、owner 再变、控制失效或持续 unknown 仍保留保护。

- [source-change-manifest.json](source-change-manifest.json)：十文件来源及分组；[source-publication-comparison.json](source-publication-comparison.json) 对照既有 GitLab 回读，九文件原字节相同，runner.py 仅 2540 处 CRLF→LF。
- [r14-build-inputs.zip](r14-build-inputs.zip)：成功轮 246 项实际构建原字节，SHA-256 `f22af3851507bbe63bb9db4ac383ab50159350bb9e2295f8d6c38dde9189a58e`；逐项索引见 [source-inputs.json](source-inputs.json)。
- [r14-reviewed-source-delta.zip](r14-reviewed-source-delta.zip)：十个当前源变更的原字节，SHA-256 `adced5997e9108974faf5d6cc87e609b3719064c2df2b4d6fc298d060831ded9`，包含不进入 APK 输入的 Python 测试文件。
- [targeted-regression](targeted-regression/cold-click-jvm.txt)、[source-python-regression.json](source-python-regression.json)、[packaged-fixes.json](packaged-fixes.json)、[selected-jvm-cases.json](selected-jvm-cases.json)：不同范围和时点的回执。
- [regression-status.json](regression-status.json)、[payload-byte-verification.json](payload-byte-verification.json)、[verification.json](verification.json)：范围、静态来源与构建汇总。
- [r14-evidence-bytes.zip](r14-evidence-bytes.zip)：本阶段 24 份 JSON、JSONL 和现有日志的发布字节归档，SHA-256 `56ff5eb0f46a34f44d41223934cebdf8a21d088584b440631e98c378fe4d6a14`。不含路径敏感内容的原件保持原字节；脱敏日志另保留原文件哈希。归档没有重跑测试或任务。
- [publication-integrity.json](publication-integrity.json)：完整发布清单和文件哈希。GitLab 文本接口可能统一换行，发布前的字节以对应 ZIP 为准。

#90 原始上游修复仍归 Yohan Wei，`61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`。此前各轮失败保留在原阶段，本轮材料不改写历史结果。
