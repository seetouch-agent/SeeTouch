# r19 候选构建与已知身份失败

**当前候选不可交付。** [#113](https://git.tongji.edu.cn/tj-cs10102302-sw/g06/seetouch/-/issues/113) 已有真实离线运行反例：先点首项，详情头尚未出现时再点推荐视频，系统仍把另一标题挂到首项，TYPE 到 Notally 后 COMPLETE，未产生 source_title_mismatch。这不是只看源码的猜测；反例使用同版真实 Runner／VideoResults、既有假设备／脚本推理夹具，候选源前后哈希一致。`1 passed` 表示反例断言成立，产品合同失败，不能当产品通过。独立原件见 [identity-counterexample](identity-counterexample/)，本层 [identity-counterexample-summary.json](identity-counterexample-summary.json) 保存实际哈希及范围；无网络／模拟器／真实模型，Native 元数据由夹具提供。

本轮相对 r18 的九项生产／测试变更按实际构建冻结。源码回读提交 `c3588c3f79c3d5a2e7621bed872b8cf101e3958a`。 #112 的改动适配默认 compact 无障碍树、保留结果排名，并读取公开详情全文；没有采用永久修改 flags 的方案。r18 同包 A/B/A 只定位 Service／Bridge 结构缺口，不代表 Python 或新 App 真实链已经通过。列表标题与详情全文可不同，r19 尝试建立点按／详情顺序关系，但上述中间换视频反例已否定其身份保持保证；详情见 [source-note.md](source-note.md)、[interpretation-boundary.json](interpretation-boundary.json)。

App 为 `1.8.0-qa.90.99.r19` / code 29，118273090 字节，SHA-256 `50c8a9c69dd3982147ca92aa9bebae26764e5161c07866d0913815b705b8e6c1`；测试 APK SHA-256 `6af542e5abd833c10e7d0725b0580d7780f2523ecc146b8e1f70b03e737a7a8c`。249 项构建输入／194 项 App 来源逐项匹配，且所有新改生产文件都已核在来源集合中。构建 2026-12-09T21:54:42.8791712+08:00—2026-12-09T22:00:10.8051786+08:00，exit0，Gradle 307 秒、包装流程 327.93 秒。JVM 179 项、0失败／0错误／1跳过，Lint50 Warning；这些结果不能盖过已复现的产品合同失败。

首轮完整 Python 现有 stdout 为 1311 passed、1 skipped、1 warning / 308.37秒，运行窗口为13:41:46—13:46:55Z，runner／video_results在13:44:01Z仍修改。因此它只作中间候选回执，**不绑定最终 Python 冻结树**。本阶段尚未收录最终修改点重测／新的完整回执；原哈希、时间及脱敏输出见 [source-python-regression.json](source-python-regression.json)。包内受控 Python 94 项、批准重放 6项通过，配置构造 5项不调用模型；86模块静态源／载荷匹配，关键JVM 14项见 [selected-jvm-cases.json](selected-jvm-cases.json)。它们各有有限范围，不否定#113反例。

执行目录的 video_path／test_video_path 是独立离线验收工具，不是生产模块，当前App没有导入它。验收工具可以拒绝中间换视频，不能因此说生产已阻止该路径；其修改与测试应另阶段绑定。真实task、冷OPEN、通知及设备矩阵也另存，不在此宣布通过。#110正文限制保留；#90原修复仍归Yohan Wei（`61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`）。

- [verification.json](verification.json)、[build-status.json](build-status.json)、[regression-status.json](regression-status.json)：实际产物／回执范围及明确不可交付状态。
- [r19-build-inputs.zip](r19-build-inputs.zip)：249项实际构建原字节，SHA-256 `1ba165dd536f7c0c024b24aac7b4fb52b2c1f19571dc4fcd96d62c8a26f3af7f`，见 [source-inputs.json](source-inputs.json)。
- [r19-test-sources.zip](r19-test-sources.zip)：130份当前测试源，SHA-256 `aa312129a1f5c5fdd7f39dce4202924fe7ec09a6d8a8c86eef15dec3495c6298`，见 [test-source-index.json](test-source-index.json)。快照不是新增一次执行。
- [r19-reviewed-source-delta.zip](r19-reviewed-source-delta.zip)：九项源变更原字节，SHA-256 `65ba057173bfc7e8a8ff1ae7bafad2f063aeb868a955c02e3c93f0d23b724cab`，见 [source-change-manifest.json](source-change-manifest.json)。
- [packaged-fixes.json](packaged-fixes.json)、[payload-byte-verification.json](payload-byte-verification.json)、[approval-replay.jsonl](approval-replay.jsonl)、[checkpoint-label.json](checkpoint-label.json)：已有执行回执与静态字节核对，不自动继承旧设备结果。
- [source-publication-status.json](source-publication-status.json)：实际收录的源码发布状态，保留首次源冻结尚未收录回执的事实。
- [r19-evidence-bytes.zip](r19-evidence-bytes.zip)：18份 JSON／JSONL／既有文本回执，SHA-256 `58c7a986e8c88a557ecd2759cb2ea3e216b55896d1939929d5db7ffb9e7961ac`。仅收本层主材料，不混入反例／真实任务等独立阶段。
- [publication-integrity.json](publication-integrity.json)：完整发布清单；文本接口可能统一换行，以对应 ZIP 原字节为准。

候选产物发布补记：[package 115](https://git.tongji.edu.cn/tj-cs10102302-sw/g06/seetouch/-/packages/115) 的服务器SHA-256及118273090字节与本地冻结包一致，见 [apk-package-receipt.json](apk-package-receipt.json)。这是有已知#113失败的可追溯候选产物，上传成功不代表可交付，也未覆盖本页的不可交付结论。
