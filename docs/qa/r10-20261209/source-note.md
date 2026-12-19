# r10 源码与验证范围

2026-12-09，r10 构建成功退出，版本为 `1.8.0-qa.90.99.r10`，versionCode 为 `20`。APK SHA-256 为 `9f0d097aabad5481a5a264a621e0933d285f9cc812069b171cd07d3370c3a33f`。当前源码的 245 项构建输入和 APK 内 192 项来源记录逐项一致，差异为空。

与 r9 对应源码快照相比，共有 12 项实际变化，集中于以下实现。

## #99 动态播放页上的确认

`seetouch/safety/action_context.py` 新增 `only_audience_count_changed`。仅在几何、节点来源、节点数量等保持一致，变化节点为指定标识的被动文字控件，且文字符合“数字人正在看”时，允许观众数刷新。可操作、焦点、密码字段以及其他属性变化均不适用，并要求页面仍有稳定的标识控件。

`seetouch/core/runner.py` 将该窄例外用于已解析目标的跨应用 OPEN。其他真实变化继续使授权失效，并记录该次打开未执行，向后续规划回注原因和用户要求的发送形式。目标或源应用变化时直接丢弃旧授权。测试在 `tests/unit/test_cross_app_bulk_safety.py`。

## #107 接管恢复后的旧检查缓存

`runner.py` 新增 `_pending_screen_was_handled`。接收到 `takeover_end` 且有待处理检查时，记录该次接管已处理。恢复后通过 `seetouch/safety/screen.py` 的 `require_complete` 参数重新检查当前界面，只有完整检查为 clear 才清除待处理缓存。当前页面仍敏感、检查未知、检查异常或设备缺少完整检查能力时继续保护。测试在 `tests/unit/test_password_hard_protection.py`。

这组是独立的缓存消费和恢复语义修改，与 #99 的观众数例外分别跟踪。游客页面是否仍被登录检测误判，需要本次真实任务另行核对。

## #108 待发原文和纯文字发送

`seetouch/reasoning/prompts.py` 明确标题、名称和编号的纯文字发送语义，要求先读全来源原文，再核对目标会话和草稿，并以实际新消息或对应发送成功回执判定完成。用户明确要求分享卡片或链接的情况仍遵循对应形式。

`seetouch/harness/context.py` 和提示解析保留“待发原文：”字段，避免普通摘要截短和历史压缩丢失原文。历史渲染使用 JSON 字符串保留内部引号、空格和标点，文字中的指令仍按内容数据处理。测试在 `tests/unit/test_context_compression.py` 和 `tests/unit/test_reasoner_entrypoints.py`。

## #100 开屏等待辅助实施

`seetouch/core/popups.py` 识别 B 站开屏覆盖层内的特定倒计时控件。`runner.py` 对此生成有界 WAIT，等待结束后重新观察，避免推理完成时跳过按钮已消失、原坐标落到首页其他入口。用户任务明确针对该弹层时不套用此等待。测试文件为 `tests/unit/test_startup_countdown.py`。本项归入过程汇总 #100。

## 提交与当前验证

上述四组共用 `seetouch/core/runner.py`。建议将 12 个文件作为一个集成提交关联 #99、#107、#108，正文说明 #100 中的开屏辅助实施，避免部分接口先提交造成中间状态不完整。版本文件 `release/version.properties` 一并更新，清单见 `r10-source-change-manifest.json`。

固定构建回执显示 JVM 163 项、零失败、零错误、一项跳过，Lint 50 个警告、零错误。直接针对 APK 内模块的 16 项受控测试通过，两种原生入口提示请求检查通过，测试回执明确未使用设备或网络。六项批准复用回归及检查点专项另有独立回执。

首轮设备专项九项均未通过，原始回执与日志保存于 `native-initial-failures/`。错误发生在测试准备阶段，包括 `fixture must be foreground`、`root=null` 和 `fixture window not ready`，测试未进入相应业务断言。这轮原始文件保持不变。

恢复测试环境后，同一 APK 在 Android 14（API 34）上的设备专项九项全部通过，新回执与九份逐项日志追加于 `native-rebound/`。两轮 APK SHA-256 一致，每项新日志均有实际 `OK (1 test)` 结果。此结果支持同包的设备专项复测通过，首轮准备失败继续保留。

`phase-result.json` 记录上述阶段。在该阶段快照时，API 36 模拟器上的真实在线任务尚无任务记录和回执，未开始实际验收。B 站到微信的端到端送达没有在这份构建及专项记录中获得通过结论。
