# r13 构建与分阶段回归记录

**正文自动输入仍不支持，#110 保持开放；标题路径的局部验收已通过，真实跨应用任务另行记录。** 本目录为 2026-12-09 的 r13 累计候选，源码提交 `480e921821336844c776613d8e02de61b98b4005`。相对 r12 共 10 项源变更：撤回未通过的正文兼容通道，返回明确的 `note_body_unsupported`；单行标题任务可选新笔记的空标题栏，并要求退出编辑后核对新增条目。用户指定正文时不能自动改到标题栏。详见 [source-note.md](source-note.md) 和 [source-change-manifest.json](source-change-manifest.json)。

APK 为 `1.8.0-qa.90.99.r13` / code 23，118207610 字节，SHA-256 `b57ea17c5cd1946fe425b1bafb531820f6339cf7ea25323d24a0c639d3ed425d`。Gradle 4 分 31 秒，包装流程 287.80 秒；JVM 共 166 项，0 失败、0 错误、1 跳过；Lint 50 Warning。246 项原始构建输入、192 项 APK 来源逐项匹配。包内 85 个 Python 模块的载荷哈希与回执吻合；相关原生来源和 DEX 符号已静态核对，未重新执行代码。

**测试记录按实际时间分开。** 首次源码运行 1282 passed、1 skipped、1 warning / 272.06 秒，期间源码仍在调整；第二次源码运行 1293 passed、1 skipped、1 warning / 304.53 秒，在最后两项测试扩展前已收集测试。两者都不能被重标为完整最终测试树通过。构建后只有 `tests/unit/test_execution_result.py` 改变，246/192 生产输入未变，不需要因此重新打 APK。旧清单、旧/新测试哈希及拦截过程见 [post-build-review-change.json](post-build-review-change.json)。随后包内受控 **82 项通过**，包含新增的焦点丢失状态和相同文字重规划到空标题两项检查。原始源码 stdout 文件的本机路径已脱敏，原文件哈希和历史阶段属性保留，见 [source-test-stage-history.json](source-test-stage-history.json)。

**标题原生专项为 API 34、同一 APK 的 1/1 通过。** [native-title/instrument.txt](native-title/instrument.txt) 和 [result.json](native-title/result.json) 为完成后的原始回执，生成标记标题在退出、强制停止并冷启动应用后仍逐字一致。测试默认路径还检查正文拒绝保持字段不变、同文不重写和不同标题不覆盖；参数来源及局限见 [capture.json](native-title/capture.json)。它没有测试真实 B 站标题选取，不证明正文自动输入或完整任务成功。

其余受控材料包括 6 项批准重放、5 项提示/配置构造、checkpoint 检查，以及 #90 原有 JVM 窗口交接用例。包内检查未使用设备或模型网络，提示构造也不是线上服务调用。覆盖率声明文件与 r12 字节相同；删除未分类适配器后范围恢复一致，见 [coverage-scope-inspection.json](coverage-scope-inspection.json)。r12 的失败原件继续保留于相邻阶段，不由本轮局部通过覆盖。#90 原始上游修复作者仍为 Yohan Wei。

真实任务的生成时点仅作为元数据记录在 [regression-status.json](regression-status.json)，没有将准备状态写成实际执行，也没有任务完成或笔记保存的验收结论；真实任务证据后续独立归档。

- [verification.json](verification.json)、[build-status.json](build-status.json)：构建结果、计时和输入来源；本机绝对路径省略，原回执/日志哈希保留。
- [r13-build-inputs.zip](r13-build-inputs.zip)：246 项实际构建原字节，SHA-256 `d532d6821a81b891d3f7fe9680c8c2760b36af0b087680183a1909234aaf533b`；逐文件索引见 [source-inputs.json](source-inputs.json)。
- [r13-reviewed-source-delta.zip](r13-reviewed-source-delta.zip)：当前八个现存变更文件的原字节，含构建后更新的测试文件；两项删除由清单列出。SHA-256 `b9d88351a2f220f5c5811a0adf49fcebc2106da432858c45f295b43f90241f34`。
- [source-publication-comparison.json](source-publication-comparison.json)：十项提交动作与既有 GitLab 回读记录对照，范围是本轮差异。继承的 runner.py 原 CRLF / 仓库 LF 差异继续由原始输入 ZIP 保留。
- [packaged-fixes.json](packaged-fixes.json)、[payload-byte-verification.json](payload-byte-verification.json)、[approval-replay.jsonl](approval-replay.jsonl)、[checkpoint-label.json](checkpoint-label.json)：受控检查与静态来源证据。
- [r13-evidence-bytes.zip](r13-evidence-bytes.zip)：23 份 JSON、JSONL 和现有日志发布前的逐字节归档，SHA-256 `761e85f7af74c04ed491d90483ad742d5de85356b2e2a13cd7a90936cc4d5013`。脱敏 stdout 保留脱敏后字节及原文件哈希；无路径敏感内容的原始回执保持原字节。本归档没有新跑任务或测试。
- [publication-integrity.json](publication-integrity.json)：所有发布文件的大小和 SHA-256；GitLab 文本接口可能统一换行，原始发布字节以对应 ZIP 为准。
