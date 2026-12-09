# r15：App 与两版仪器测试包

本轮处理 #111 确认通知进入模型截图的问题，源码提交 `6515b958125b4be5caa4cf4b0fb7e5a1fe553aad`，共六个修改文件。实现包括独立确认通知 ID、进度及确认通知的分组静默、确认结束后的取消，以及旧确认按钮的任务/确认身份校验。详见 [source-note.md](source-note.md)。**构建和受控结果不等于新仪器方法或真实任务已通过。** 本阶段未收录新仪器方法的实际执行回执，也没有“横幅从此不再出现”或整包通过结论。

必须区分三个产物：

| 产物 | SHA-256 | 对应来源 |
| --- | --- | --- |
| 实际 App，code 25，118207922 字节 | `776d2977417cd3bffd4caa13e34247ae3084e4d46950e2ba9f4bba48ca127ada` | 192 项生产来源与当前 App 源码一致 |
| 原测试 APK，1671973 字节 | `eeaed11c3a90145f791cb0955463bb633bb134fdd9766e9556d2d3588a846b8f` | NativePending 源 `2db128a3…`，首次构建快照 |
| 单独重编测试 APK，1672353 字节 | `6af542e5abd833c10e7d0725b0580d7780f2523ecc146b8e1f70b03e737a7a8c` | 当前 NativePending 源 `5db89938…` |

首次 App/测试整体构建成功，Gradle 4 分 21 秒、包装流程约 282.50 秒，JVM 169 项中 0 失败、0 错误、1 跳过，Lint 50 Warning。构建后仅 `NativePendingConfirmationInstrumentedTest.kt` 漂移；保存的旧版与原 246 项清单完全吻合，因此原构建 ZIP 保留旧版，当前审阅 ZIP 保留新版。新增活动任务前置检查、300ms 等待、空值安全及已取消 PendingIntent 的处理，不能静默算进旧测试包。

随后单独重编 `assembleDebugAndroidTest` 成功，Gradle 2 分 52 秒、包装流程约 188.92 秒，显式引用同一个 App；App SHA 未变。231 项非仪器输入匹配原 App 阶段，新 246 项全部匹配当前源码。新断言文字在旧测试 DEX 不存在、在新测试 DEX 中存在，提供静态来源佐证；它不能证明断言已经执行。JVM 和 Lint 汇总仍来自首次构建，并未假称只重编测试包时又执行了一次。

Python stdout 为 1307 passed、1 skipped、1 warning / 320.04 秒，包内 Python 受控 94 项、批准重放 6 项通过，配置/提示构造 5 项均不调用模型服务。85 个 Python 模块源和载荷已静态核对。原始 [packaged-fixes.json](packaged-fixes.json) 明确绑定 App 与旧 `eeae…` 测试包，不能把其中方法 DEX 证据当作新 `6af…` 包的执行结果。四个选定 JVM 用例，包括旧通知身份拒绝和既有 #90/HOME 合约，见 [selected-jvm-cases.json](selected-jvm-cases.json)。

- [verification.json](verification.json) / [build-status.json](build-status.json)：首次实际 App 与原测试包构建；[test-rebuild/verification.json](test-rebuild/verification.json) / [build-status.json](test-rebuild/build-status.json)：引用原 App 的新测试包构建。
- [test-source-drift.json](test-source-drift.json)、[test-source-versions](test-source-versions/snapshot-to-review.patch)、[source-change-manifest-before-test-rebuild.json](source-change-manifest-before-test-rebuild.json)：旧新源码、哈希、差异和历史阶段原样保留。
- [r15-app-build-inputs.zip](r15-app-build-inputs.zip)：原整体构建 246 项字节，含旧 `2db…` 测试源，SHA-256 `1f5fc8c9e5b4c0d83a3f0deb1412d996f35733d5c90469a2f4e230154f780e98`。
- [r15-test-rebuild-inputs.zip](r15-test-rebuild-inputs.zip)：单独重编测试阶段 246 项当前字节，含新 `5db…` 测试源，SHA-256 `280d00e3321d7d8662e2245eb40db0ae973a0f58fce5eccc6ee214bdc9f0cc37`。
- [r15-reviewed-source-delta.zip](r15-reviewed-source-delta.zip)：当前六文件审阅原字节，SHA-256 `c25e99dfdef7a81ea8ca0085ef6b2e1e5acb3b8bea9a685da0cd04e2e667ab3b`；逐文件来源见 [source-change-manifest.json](source-change-manifest.json)。
- [regression-status.json](regression-status.json)、[payload-byte-verification.json](payload-byte-verification.json)、[source-python-regression.json](source-python-regression.json)：各自范围与执行边界。
- [r15-evidence-bytes.zip](r15-evidence-bytes.zip)：22 份 JSON、JSONL、源版本及 patch 的发布字节归档，SHA-256 `17ab2fae9eed9a27f2c8f93a81e6212046d9b2106837c13768923367b749b771`。脱敏 stdout 保留原文件哈希，其余原件保持字节；归档没有重跑测试。
- [publication-integrity.json](publication-integrity.json)：完整发布清单及哈希。GitLab 文本接口可能统一换行，原始发布字节以对应 ZIP 为准。

真实任务后续独立归档。#110 正文仍不支持；#90 原上游修复仍归 Yohan Wei（`61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`），不因本轮归档重新归属。
