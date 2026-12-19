# r20 停点归档：候选构建，未做设备验收

按用户要求，只收尾当时正在运行的r20构建／核包、现有测试记录及归档，之后停止。**r20未做模拟器／设备实测，#113未最终验收，不能作为已通过版本交付。** 没有为本归档启动测试、包内回放或新任务；现有构建本身包含的JVM／Lint检查如实保留。

实际源码回读提交 `2bf8ccd8c3a7fc2131bbcf6a0133634a759f6f72`。 本轮候选以 Native BiliWindowTrail 及桥／controller提供连接、任务／修订、边界／变化和窗口标记，runner据此处理来源选中、详情及失效，另核对“简介”入口。新生产类已入核心覆盖率清单。当前实现和适用边界见 [source-note.md](source-note.md)、[interpretation-boundary.json](interpretation-boundary.json)，不把独立验收helper当成App生产模块，不把r19反例或中间测试结果当成r20最终结论。

实际App为 `1.8.0-qa.90.99.r20` / code30，118305538字节，SHA-256 `25b26775e8b9c1f5eee8aa31896fa62acfbc644ce2eb4f76af46a3fc54859d8f`。251项构建输入／195项App来源与冻结源逐项一致，全部新增／修改生产文件均检查在实际来源集合内。构建 2026-12-09T22:26:46.7874043+08:00—2026-12-09T22:31:00.0786852+08:00，exit0，Gradle 238秒，包装流程 253.29秒；JVM 182项、0失败／0错误／1跳过，Lint50 Warning。服务器候选包已核验，见 [apk-package-receipt.json](apk-package-receipt.json)（package 116）。 构建成功不等于真实身份链或整包验收。

已有Python中间记录按发生顺序保留：首轮1 failed／6 passed（3.79秒）；第二轮1 failed／6 deselected（1.26秒），其外层shell退出0仍是pytest失败；随后10 passed（13.31秒），再有身份相关8 passed（18.31秒）。[development-history/capture.json](development-history/capture.json) 说明这些来自已有执行记录的stdout提取，不是当时独立保存的原stdout磁盘文件。TXT统一LF，原可见CRLF字符串保留；第3份TXT只取pytest段。首条原有乱码照存，不重构中文；精确开始时刻／当时导入源指纹未导出，不补造。

首失败的实际trace／交互保存在 [development-history/baseline-01/](development-history/baseline-01/)：两步后ABORTED/model_unable，ranked_video_invalidated为click_left_source_unchanged，最终写入空。这里只陈述原轨迹，不先判产品回归或夹具错误。原SQLite未打开或复制，两张PNG是测试夹具合成图，不是设备截图。JSON中机器路径改为相对路径，原SHA／公开SHA及变换见publication-relations；当时没有完整导入指纹，当前可得源hash也不冒充原输入。

- [verification.json](verification.json)、[build-status.json](build-status.json)、[regression-status.json](regression-status.json)：实际产物及未验收状态。
- [r20-build-inputs.zip](r20-build-inputs.zip)：251项实际构建原字节，SHA-256 `3bc4bd2ff0f80a8a91db4e2f13ffb76707bfcabac4e427a08146b9e6e1a5d7f8`，见 [source-inputs.json](source-inputs.json)。
- [r20-test-sources.zip](r20-test-sources.zip)：132份当前测试源，SHA-256 `261a5dce667190b727717a9d356b7f06454288aabebca3703a6e553538f80ffe`，见 [test-source-index.json](test-source-index.json)。快照不是新增执行。
- [r20-reviewed-source-delta.zip](r20-reviewed-source-delta.zip)：10项变化的原字节，SHA-256 `00fc9919cb00b05b43bdfc59d24b7adcf5321085e19f83a3740fa9c88d07bbc8`，见 [source-change-manifest.json](source-change-manifest.json)。
- [static-payload-inventory.json](static-payload-inventory.json)：79个包内Python成员的只读哈希清单；没有重新编译、导入或执行这些代码，也不沿用r19的94项包内回放等数字。
- [window-trail-jvm-cases.json](window-trail-jvm-cases.json)：本次已在跑的构建中3项新窗口轨迹单元用例，未重新运行，不等于真机事件交付验证。
- [source-publication-status.json](source-publication-status.json)：实际收录的源码回读状态，保留首次源冻结尚未收录回执的事实。
- [r20-evidence-bytes.zip](r20-evidence-bytes.zip)：24份JSON／JSONL／既有stdout公开字节，SHA-256 `cdceaf86640082f588b3448bd040c77f1b7916baf040474ccb33e405dcd3c134`。其中首失败JSON作路径脱敏并列原哈希，不能称为未变的原字节。
- [publication-integrity.json](publication-integrity.json)：完整发布清单；文本接口可能统一换行，以对应ZIP为准。

剩余验收未完成，按用户停点停止推进。#110正文限制保留；#90原修复继续归Yohan Wei（`61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`）。
