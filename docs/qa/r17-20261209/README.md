# r17 构建与条件回归记录

本轮关联 #102，三个相互依赖的源码／测试文件调整明确目标启动期限、目标窗口访问序列和异步读取通报顺序，另递增临时版本。首次冻结时尚未收录源码发布回执；现补入实际四文件回读提交 `0f5d0ae967665780f133389f7af9eaf467260b3a`，首次未知状态、旧完整性哈希及本次补记时点均保留在发布状态记录中。 **本材料不作真实跨应用任务、明确 OPEN 冷启动、无卡片复发或整包通过结论。** 实现细节见 [source-note.md](source-note.md)，真实阶段单独记录。

r16 已有冷 OPEN 日志实际记录 `no_root → missing_child`、扫描 7498ms 和接管；它没有读取序号，不能证明扫描乱序。r17 的 `LaunchReadOrder` 是针对源码可见竞态的候选防护，只抑制同 scope 对象、同一当前明确目标窗口上、更晚完整 clear 之后才返回的旧 unknown 通报。动作前强制检查不复用旧 clear；sensitive 不受抑制。明确目标重试期限为 18 秒，无目标为 6 秒，阻塞扫描／既有迟到新窗立即复查可能超过该期限。三个目标窗口及回转限制针对明确目标每次结果的 window 序列，不能扩成全部 inspectedWindow 历史或无目标路径；见 [interpretation-boundary.json](interpretation-boundary.json)。

App 为 `1.8.0-qa.90.99.r17` / code 27，118223886 字节，SHA-256 `d9bc923610b500ef9fccdbec5c0a6a14f9cc37ef4dcbd690e18de36acdbb8732`。测试 APK 为 1672353 字节，SHA-256 `6af542e5abd833c10e7d0725b0580d7780f2523ecc146b8e1f70b03e737a7a8c`；测试包与旧版字节相同不意味着已在本 App 上执行。246 项构建输入、192 项 App 来源与当前源码零差异；所有归档中的构建测试源亦逐项匹配。

构建为 20:46:23—20:51:05（UTC+8），exit 0；Gradle 4 分 24 秒，包装流程 281.65 秒。JVM 共 174 项，0 失败、0 错误、1 跳过；Lint 50 Warning。完整 Python 现有输出为 1307 passed、1 skipped、1 warning / 317.61 秒；原 stdout 属性、原哈希和本机路径脱敏见 [source-python-regression.json](source-python-regression.json)。包内受控 Python 94 项、批准重放 6 项通过，配置构造 5 项不调用模型；85 个 Python 模块源与载荷静态匹配。这些受控／静态检查均不代替设备执行。九项新旧关键 JVM 原 XML 通过记录见 [selected-jvm-cases.json](selected-jvm-cases.json)。

本阶段未收录真实任务、冷 OPEN、通知仪器执行或设备矩阵结果，不继承旧包的真实通过结论。#110 正文仍不支持；#90 原始修复保留 Yohan Wei（`61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`）归属。

- [verification.json](verification.json)、[build-status.json](build-status.json)、[regression-status.json](regression-status.json)：实际产物、时点及各自范围的结果。
- [r17-build-inputs.zip](r17-build-inputs.zip)：246 项实际构建源原字节，SHA-256 `3a86c44b889bafad06944295d52aef9af7b3d2ba733b9ad8a007e4746aaa92f0`，索引见 [source-inputs.json](source-inputs.json)。
- [r17-test-sources.zip](r17-test-sources.zip)：129 份当前测试源，SHA-256 `5fe924c1fb45b844772d341f95f21e64d17af4844421b41ab160bfa0cfef2d9d`；范围、时点、逐项哈希和构建归属见 [test-source-index.json](test-source-index.json)。归档不是新增一次测试。
- [r17-reviewed-source-delta.zip](r17-reviewed-source-delta.zip)：四项变更原字节，SHA-256 `a52df0c3380a3d0fe7f3044714bcd80e17db204f250813286b9f3f8ffe8b37be`，见 [source-change-manifest.json](source-change-manifest.json)。
- [packaged-fixes.json](packaged-fixes.json)、[payload-byte-verification.json](payload-byte-verification.json)、[approval-replay.jsonl](approval-replay.jsonl)、[checkpoint-label.json](checkpoint-label.json)：已有执行回执与静态字节核对，无新增重跑。
- [source-publication-status.json](source-publication-status.json)：冻结时已收录的源码发布回执状态。
- [r17-evidence-bytes.zip](r17-evidence-bytes.zip)：17 份 JSON、JSONL 及已有文本回执的发布字节，SHA-256 `2365d2a0091b52ee29657539ee431cdd803efc0e500a8e42a5cb3f8182344992`。stdout 仅脱敏本机路径并保留原哈希，其余原件保持原字节。
- [publication-integrity.json](publication-integrity.json)：完整发布清单；文本接口可能统一换行，原始发布字节以对应 ZIP 为准。

安装包后续发布补记：[APK package 113](https://git.tongji.edu.cn/tj-cs10102302-sw/g06/seetouch/-/packages/113)，服务器记录的118223886字节和SHA-256与本地冻结包一致，见 [apk-package-receipt.json](apk-package-receipt.json)。发布成功不替代真实任务内容验收。
