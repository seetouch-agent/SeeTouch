# 历史文本脱敏（#26）

负责人：马智。基线：`main 4255ee6`。本次只补手机号、邮箱在历史文本中的处理，不改变任务实际输入。

## 改动

- Python 增加 `CredentialRedactor.artifact()`，只用于 Session 的 trace、summary、交互文件，以及 SQLite 历史记录、评价、详情和 ZIP 导出。
- Android 增加 `CredentialPrivacy.redactArtifactJson()`，在 `TaskResultStore.write()` 统一处理结果和评价文件，避免旧结果缓存留下原文。
- 大陆手机号和常见邮箱分别替换为 `[已隐藏手机号]`、`[已隐藏邮箱]`；原有密码、验证码和密钥过滤保留。
- 运行时 `text/output/clean` 与 Kotlin `redact/redactJson` 不增加联系信息过滤。合法 TYPE 操作仍可输入完整电话或邮箱，不能先打码再让设备输入占位符。
- 保留任务、事件、经验编号和截图路径等结构引用，以及时间、Token 等数值，避免破坏查询、回放或删除。

## 验证

`pytest tests/unit/test_history_pii_redaction.py -q`：3 passed。覆盖运行时 TYPE、Session 文件、SQLite 列和 JSON、ZIP 中五份文本，以及遗留导入再导出；Python 修改文件 Ruff 通过。

分离后的本分支独立验证：`pytest tests/unit/test_history_pii_redaction.py tests/unit/test_c_safety_regression.py tests/unit/test_history_store.py -q`，85 passed、1 skipped（Windows 符号链接权限），Ruff 通过。无需依赖 #49 的批量删除改动。

Android 增加 `CredentialPrivacyArtifactTest` 两条、`TaskResultStoreTest` 两条测试，检查保存、重开和评价，以及运行时输入、引用和数值保持。本轮合并候选代码的 JVM 全量结果：82 passed、1 skipped、0 failures / errors；其中上述四条新增测试全部通过。跳过项是本机符号链接权限。

## 边界

这是格式匹配的文本处理，不能承诺识别全部个人信息。截图不做 OCR 或图像打码；姓名、地址、任意国际电话号码、业务秘密仍可能存在。勾选导出截图前需要检查。

不自动重写已有原始文件；遗留文件导入后的历史视图与导出会打码，但原文件需按原有删除流程处理。结构编号和路径为了保持引用可用而保留，不应把真实个人信息设计进这些字段。其他模块的日志、经验库不因此视为已完成全面隐私治理。
