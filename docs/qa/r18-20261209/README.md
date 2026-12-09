# r18 构建与条件回归记录

本轮关联 #112，围绕 B 站已知搜索卡片结构输出所属类型／原文／列表顶部标记，经 Native 行合同传入 Python，供模型和跨应用来源保留使用。源码回读提交 `afee0a45626684c2ee848e9a6875770d93ae83a0`。 **本材料不作真实跨应用内容正确、冷 OPEN、通知／设备矩阵或整包通过结论。** 实际范围见 [source-note.md](source-note.md) 与 [interpretation-boundary.json](interpretation-boundary.json)。

r17 本次原图已证实账号卡标题误选；原有模型输入丢失卡片所属关系是可验证的合同缺口，也只是可能机制，不写成唯一根因。r18 是已知 B 站 Native 布局专用分类，不是所有 APP 的通用 parent_index 树。父子关系留在 Kotlin 内部推导标签，识别内嵌视频／直播／独立视频。主卡外链下载 CTA 排除，search_sub_card购物附件不改变父视频类型，ad_tint_frame／ad_tag 本身不自动排除结构有效的视频；未知前项、截断、不可信树或列表未证实顶部时，不断言全列表首项。旧 9 段行与新 12 段标签行兼容，原文额外校验包、资源、类、预览和敏感／编辑状态。

runner 将来源角色原文带入当前／先前 B 站结果上下文。防错 TYPE 只针对明确的首视频标题原样保存单条笔记指令、已核验首项原文、Notally 当前空的非密码 EnterTitle；在该范围内，任何不同拟标题都改为 WAIT。翻译／改写等附加要求、非空标题、正文／其他字段、其他 APP、前台异常或首项未核验均不套用，不当作通用内容答案校验。角色数据也不授予操作权限。

App 为 `1.8.0-qa.90.99.r18` / code 28，118256882 字节，SHA-256 `7178d2ac4b1792d04af7ba7acf08077a5fd91f7480c0a05528bcb9b6763e78e4`。本轮测试 APK 1672353 字节，SHA-256 `6af542e5abd833c10e7d0725b0580d7780f2523ecc146b8e1f70b03e737a7a8c`。249 构建输入、194 App 来源逐项匹配当前冻结源；原文输入 ZIP 与完整测试源 ZIP 分开。r17 后补 d296 通知测试属于单独测试 APK／失败阶段，不冒称已包含在本轮测试包或 canonical 源中；以当前构建输入的实际 NativePending 测试源为准。

构建 2026-12-09T21:15:57.9120586+08:00—2026-12-09T21:20:54.6701247+08:00，exit 0；Gradle 274 秒，包装流程 296.76 秒。JVM 177 项，0 失败、0 错误、1 跳过；Lint 50 Warning。完整 Python 现有 stdout 为 1310 passed、1 skipped、1 warning / 309.56 秒；原文件哈希、归档时点和本机路径脱敏见 [source-python-regression.json](source-python-regression.json)。该次输出创建后，三份 Kotlin 运行／测试源在 21:13:33–34 仍有修改；Python 自身修改在 21:12:00、输出创建 21:12:44 之前已稳定，最终 Kotlin 由后续成功构建／JVM验证，不能把该输出写成所有源冻结后再跑的完整全源回归。包内受控 Python 94 项、批准重放 6 项通过，配置构造 5 项不调用模型；86 模块源与包内载荷静态匹配。关键新旧 JVM 12 项的已有 XML 通过记录见 [selected-jvm-cases.json](selected-jvm-cases.json)，不等价于设备执行。

开发中早期 app-context 定向回归先 1 failed / 6 passed（4.74s），随后两次为 7 passed（4.70s／4.78s）。[development-history/capture.json](development-history/capture.json) 明确这三份是既有执行记录中观察留存的 stdout，不是当时独立保存的原磁盘 stdout；三份 TXT 统一 LF，原 CRLF 字符串与未截断标记保留。没有旧测试源快照，不据此独自断言产品根因，也不以最终通过抹去早期失败。

- [verification.json](verification.json)、[build-status.json](build-status.json)、[regression-status.json](regression-status.json)：产物和不同回归范围。
- [r18-build-inputs.zip](r18-build-inputs.zip)：249 项实际构建源原字节，SHA-256 `5b6744009b5a0faf3cf5be6d90a8c9062e86298c39a9f9dcc0817d1ad65a7e17`，索引见 [source-inputs.json](source-inputs.json)。
- [r18-test-sources.zip](r18-test-sources.zip)：130 份当前测试源，SHA-256 `06e8669a94b6b38e78be352b7b427a734a873f570e2a40d7fb4fa365276cfd4e`，范围／逐项来源见 [test-source-index.json](test-source-index.json)。快照不是新增测试。
- [r18-reviewed-source-delta.zip](r18-reviewed-source-delta.zip)：11 项源变更原字节，SHA-256 `d4d7db93345584497bc04cee247c2d4fd38616b187600a22a6560f818186df67`，见 [source-change-manifest.json](source-change-manifest.json)。
- [packaged-fixes.json](packaged-fixes.json)、[payload-byte-verification.json](payload-byte-verification.json)、[approval-replay.jsonl](approval-replay.jsonl)、[checkpoint-label.json](checkpoint-label.json)：本轮已有回执与静态比较，不继承旧包实际执行通过。
- [source-publication-status.json](source-publication-status.json)：冻结时实际收录的源码发布状态。
- [r18-evidence-bytes.zip](r18-evidence-bytes.zip)：21 份 JSON／JSONL／既有文本回执，SHA-256 `98d8ebf7bda26eae1314d85501c6c53552597dc772121f28e64c5c627090f19e`；PNG／源 ZIP 不在此字节包内。stdout 仅脱敏本机路径并保留原件哈希，历史观察记录保留其属性。
- [publication-integrity.json](publication-integrity.json)：完整发布清单。文本接口可能统一换行，原字节以对应 ZIP 为准。

真实任务／失败证据另阶段保留。#110 正文仍不支持；#90 原修复保留 Yohan Wei（`61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`）归属。

发布补记：实际源码提交 afee0a45626684c2ee848e9a6875770d93ae83a0 已按11文件回读核验；runner.py 在文本发布时仅 CRLF→LF，原构建字节和各自SHA保留在 source-publication-status.json／输入ZIP。首次源冻结尚未收录回执的状态仍保留。安装包 [package 114](https://git.tongji.edu.cn/tj-cs10102302-sw/g06/seetouch/-/packages/114) 的服务器哈希与118256882字节已核验，见 [apk-package-receipt.json](apk-package-receipt.json)；发布成功不替代真实任务验收。
