# r16 构建与条件回归记录

本轮关联 #102，四个修改文件保存实际检查窗口 `inspectedWindow`，并为有效启动范围内一次迟到读取得到的精确新目标窗补一次立即检查。源码回读提交 `99af222b2adb9cd1f617ecf280eefdba3d682611`。 **这份构建与受控材料不作真实跨应用任务、无卡片复发或整包通过结论。** 实现边界见 [source-note.md](source-note.md)。

r15 的普通 OPEN、绑定 HOME OPEN 和已核 HOME 坐标点按已经安装 LaunchWait；本轮未新增这些安装位置。新增分支只在读取始于有效启动范围、超时返回 `window_changed` 且确切新窗口尚未被检查时使用。稳定 unknown、其他 owner、再次换窗、敏感内容或控制失效仍保留保护。11035ms 的 JVM 条件模拟不能倒推 r15 每次 unknownCause 已证实，见 [interpretation-boundary.json](interpretation-boundary.json)。

App 为 `1.8.0-qa.90.99.r16` / code 26，118224014 字节，SHA-256 `91bbb1c7945da5747e6c93b2f9dc8aef09b54f1bc7ec52a237eaf212ab48c70e`。测试 APK 为 1672353 字节，SHA-256 `6af542e5abd833c10e7d0725b0580d7780f2523ecc146b8e1f70b03e737a7a8c`；字节与 r15 后期测试包相同不等于在新 App 上已经执行通过。246 项构建输入、192 项 App 来源与当前源码零差异，没有 r15 当时那种仪器测试源漂移。

构建为 20:12:19—20:17:06（UTC+8），exit 0；Gradle 4 分 26 秒，包装流程 286.76 秒。JVM 共 171 项，0 失败、0 错误、1 跳过；Lint 50 Warning。完整 Python 输出为 1307 passed、1 skipped、1 warning / 338.46 秒；原输出文件时点、原哈希、脱敏范围和归档时点见 [source-python-regression.json](source-python-regression.json)，不把 Python 回归解释为设备真实任务。包内受控 Python 94 项、批准重放 6 项通过，配置构造 5 项不调用模型；85 个 Python 模块源和载荷静态匹配。选定六项 JVM 用例见 [selected-jvm-cases.json](selected-jvm-cases.json)。

真实首次复杂任务以 CLICK 开始；另外的明确 OPEN 冷启动补测必须分开记录，不能合并成复杂场景已经通过。本阶段没有收录它们的当前运行或验收结论，也不继承旧 App 的原生执行结果。#110 正文仍不支持；#111 既有通知实现保留；#90 原始修复仍归 Yohan Wei（`61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`）。

- [verification.json](verification.json)、[build-status.json](build-status.json)、[regression-status.json](regression-status.json)：实际产物、时点与不同范围的结果。
- [r16-build-inputs.zip](r16-build-inputs.zip)：继续沿用原已冻结 246 项构建字节，SHA-256 `db2aadb4e7a4c585a834f9504443eb6e4472d8712f77d3625963a4cafa0b3e7d`；没有重建覆盖。索引见 [source-inputs.json](source-inputs.json)。
- [r16-test-sources.zip](r16-test-sources.zip)：129 份当前测试源，范围为 root Python tests、内部测试以及 Android unit/instrumentation；SHA-256 `c95e2c9b00b3213a9d253404e5c4b5c1682cfbf1f8834b2640e06280cc153a0b`。逐项哈希和构建归属见 [test-source-index.json](test-source-index.json)。测试源快照不替代执行回执。
- [r16-reviewed-source-delta.zip](r16-reviewed-source-delta.zip)：四个变更源的原字节，SHA-256 `6ed998dc89ac028775c0eab28fea688b5a24908b1dc3c446eb0a5c22a07e03da`；清单见 [source-change-manifest.json](source-change-manifest.json)。
- [packaged-fixes.json](packaged-fixes.json)、[payload-byte-verification.json](payload-byte-verification.json)、[approval-replay.jsonl](approval-replay.jsonl)、[checkpoint-label.json](checkpoint-label.json)：已有回执与静态核对，无新增测试执行。
- [source-publication-status.json](source-publication-status.json)：冻结时已收录的源码发布回执状态，未用旧提交冒充本轮发布。
- [r16-evidence-bytes.zip](r16-evidence-bytes.zip)：16 份 JSON、JSONL 和现有文本回执的发布原字节，SHA-256 `044b5e4229d0c06988c6276475be0bc08b0cff47ec1ba14d5c1c0e68bbe12c74`。stdout 仅脱敏本机路径并保留原哈希；其余原件保持原字节。
- [publication-integrity.json](publication-integrity.json)：完整发布清单与哈希；文本接口可能统一换行，原始发布字节以对应 ZIP 为准。
