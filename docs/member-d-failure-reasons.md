# 失败原因分类补齐（#46）

负责人：马智。基线：`main 4255ee6`。

原来 Python 返回 `network_error`、`server_error` 或 `rate_limit` 时，Android 会落到设备错误兜底，可能提示用户检查无障碍权限。本次在 `FailureReason` 中补齐三类映射：

| 稳定错误码 | 展示与建议 |
|---|---|
| `network_error` | 网络连接失败；检查网络或代理，恢复后重试 |
| `server_error` | 模型服务暂时异常；稍后重试或检查服务商状态 |
| `rate_limit` | 模型请求过于频繁；稍后重试或降低频率 |

保持稳定 `reason_code` 优先。兼容旧 `aborted_reason` 的连接、DNS、429 和 502/503/504 等文字形式；不将服务端原始错误细节写入结果 JSON。

新增两条 `TaskResultTest`，分别覆盖稳定码的序列化/重读、旧记录分类，并确认截图和交互不可用等原分类仍然保留。本轮合并候选代码的 JVM 全量结果：82 passed、1 skipped、0 failures / errors；其中本文件新增的两条测试通过。跳过项是本机符号链接权限。

本项只调整结果展示和历史兼容，不增加自动重试或改动执行引擎的错误策略。
