# r12 构建及回归记录（含失败）

**r12 仍未通过验收：完整源码的覆盖率范围门禁失败，Notally 原生输入专项也失败。** 此目录同时保留成功的构建及包内受控结果与这两项失败，不作“全部测试通过”结论。记录日期为 2026-12-09，源码提交 `7293a7505a8990e8ea97719585a0ec62bd1a1334`。本轮相对 r11 有 17 文件变化，分别关联 #94 启动结果分类、#109 菜单子串误判、#110 Notally 正文输入兼容。详细实现边界和原修复归属见 [source-note.md](source-note.md)，逐文件清单见 [source-change-manifest.json](source-change-manifest.json)。

APK 为 `1.8.0-qa.90.99.r12` / code 22，118224078 字节，SHA-256 `035078a5037189413c97d2dd87c58ca437a07b6135736f48fbf7e45481613889`。Gradle 构建成功，日志时长 4 分 36 秒，包装流程 293.67 秒；JVM 共 166 项，0 失败、0 错误、1 跳过；Lint 为 51 Warning，其中新增 `DiscouragedApi` 对应目标应用字段资源 ID 查询，不等同于功能测试失败。

来源核对为 247 项构建输入、193 项 APK 来源，全数匹配。包内 11 个 Python 模块的载荷哈希与受控回执吻合，4 个原生源文件来源及相关 DEX 符号也已核对，见 [payload-byte-verification.json](payload-byte-verification.json)。该静态核对没有执行代码。回执自身记录的源码与编译代码比较见 [packaged-fixes.json](packaged-fixes.json)。

包内受控 Python 用例 63 项通过，另有 6 项批准重放、6 项笔记桥接状态对照、2 项提示构造检查及 checkpoint 检查。包内用例未使用设备或模型网络；桥接状态对照不替代真实输入会话验收。本阶段冻结时尚无常规 combined 套件回执，不能声称该套件通过；Notally 独立原生专项的失败见下文。

完整源码 `python -m pytest tests -q` 实际为 **1 failed、1281 passed、1 skipped、1 warning，320.66 秒，exit 1**。失败是新增 `device/NoteBodyInput.kt` 未列入 Gradle 的 `coreSources` / `androidSources` 覆盖率范围。原命令结果属于实际执行时的观察留存，没有独立原始 stdout 文件；[observed-source-tests.json](observed-source-tests.json) 保留这个属性、失败全文和原记录哈希，仅省略本机安装路径。[coverage-scope-inspection.json](coverage-scope-inspection.json) 是对冻结声明的只读解析，不是新跑测试。

**#110 原生专项未通过。** API 34、同一 APK 的 `NotallyBodyInputTest#emptyLocalBodyCommitsOnceAndRestoresInputSession` 运行 1 项、失败 1 项，期望 `completed`，实际 `note_write_unverified`，失败在第 44 行。原始 [instrument.txt](notally-input-failure/instrument.txt)、[result.json](notally-input-failure/result.json) 和冻结来源说明 [capture.json](notally-input-failure/capture.json) 独立保存。首个输入完成断言已失败，后面的逐字一致、避免覆盖和输入标志恢复断言没有执行到，不能计为通过。此状态不能直接推定完全未写入或某个具体根因，也不能由后续版本的成功覆盖。各项边界及冻结时点见 [regression-status.json](regression-status.json)。

#109 的原误判输入另有 [more-options-classifier-replay.json](more-options-classifier-replay.json)：同一份完整第 7 步 UI 和第 8 步 CLICK 摘要，在 r11 判为未知人数群发、在 r12 返回空上下文；仅把“更多选项”替换为真实“多选”标签，r12 仍要求人数。源码 SHA 已对应冻结 APK 来源。这是无设备、无网络的源分类器对照；完整第 8 步现场 UI 仍缺，不能替代 #110 输入落字或笔记保存验收。

此记录不作真实跨应用任务通过结论。B 站自身启动 ANR 是否还会发生、真实任务能否选对完整标题并在 Notally 保存，均须看后续独立阶段材料；#94 的分类修正本身不修复第三方应用 ANR。

- [verification.json](verification.json)：APK、签名、构建输入数量、JVM 和 Lint 汇总原回执。
- [build-status.json](build-status.json)：构建时间和退出码；原回执/日志哈希保留，机器绝对路径省略。
- [source-inputs.json](source-inputs.json) 与 [r12-build-inputs.zip](r12-build-inputs.zip)：247 项原始输入逐文件哈希和原始字节；ZIP SHA-256 `adcbd411181821717fa0b9d80ce8653eb782a7c3e5887528e4c4ac10cae40d8d`。
- [source-publication-comparison.json](source-publication-comparison.json)：16 文件与已记录的 GitLab 回读字节相同，runner.py 仅 CRLF 转 LF。输入 ZIP 保留实际构建原字节。
- [packaged-fixes.json](packaged-fixes.json)、[approval-replay.jsonl](approval-replay.jsonl)、[checkpoint-label.json](checkpoint-label.json)：受控回执原字节。
- [r12-evidence-bytes.zip](r12-evidence-bytes.zip)：本阶段 19 份 JSON、JSONL 及现有日志的逐字节归档，不含 Markdown、源码 ZIP 和完整性清单自身；SHA-256 `3a4652ecdf0ec8f3442378c3f7a56d555e9b5ee4e3a45ba2fcd23fa929f71ffc`。这是已取得材料的打包，没有新增任务或重跑。
- [publication-integrity.json](publication-integrity.json)：本目录文件大小和 SHA-256；GitLab 文本接口可能统一换行，原始文本字节以回执 ZIP 为准。
