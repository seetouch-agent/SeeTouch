# r9 源码与验证核对

2026-12-09 核对完成。r9 与已发布 r8 对应源码快照相比，共有 14 个真实源文件、测试和版本信息变更。构建输入 245 项、APK 内来源记录 192 项均与当前 r9 源码逐字节一致，差异为空。

候选版本为 `1.8.0-qa.90.99.r9`，versionCode 为 `19`，APK SHA-256 为 `2630e82b8db18e64a3f86e7bf33d88f3314367716f9eea8c8c430b9bf49b77e7`。现有 r8 远端核对参考为分支 `fix/2454266-r8-task-recovery-20261209` 的 `7f42d0321182dae2795bcc72b8ff988286a075bc`。少数 r8 远端文件仅存在换行格式差异，完整逐文件记录已保留在本次清单中。

## #102 窗口一致性和冷启动

新增 `SafetyWindow(owner,id)` 与 `WindowScan`，扫描完成后核对当前窗口。过期窗口的 unknown 结果重新检查，再决定是否请求接管。由批准的应用启动创建与目标、源窗口、任务代次和控制修订绑定的最长 6 秒等待，等待期间仍要求目标树完整。出现敏感结果会立即返回，目标改变或控制失效不会继续沿用启动等待。

本组涉及以下文件。

- `android/app/src/main/java/com/seetouch/app/device/ScreenSafety.kt`
- `android/app/src/main/java/com/seetouch/app/device/SeeTouchAccessibilityService.kt`
- `android/app/src/main/java/com/seetouch/app/bridge/DeviceBridge.kt`
- `android/app/src/test/java/com/seetouch/app/device/ScreenSafetyTest.kt`

新增单元测试覆盖慢冷启动、源窗口短暂恢复、旧窗口结果、第三方窗口、控制变化、截止时间和敏感结果立即返回。

## #96 搜索提示与真实输入

Android 节点在占位提示显示时附带 `hint` 元数据。Python 节点将其保存为 `shown_hint`，保留空的真实 `text`。焦点读取也将显示中的 hint 视为空值，真实输入恰好与 hint 相同仍可正常读取。相关格式解析保持兼容，并继续隐藏密码字段内容。

模型指令明确 TYPE 使用完整文本替换当前焦点框。对已聚焦输入框无效果的长按，运行记录提示直接 TYPE 完整目标文本。本组涉及以下文件。

- `android/app/src/main/java/com/seetouch/app/device/SeeTouchAccessibilityService.kt`
- `android/app/src/main/java/com/seetouch/app/device/UiNodeFlags.kt`
- `android/app/src/androidTest/java/com/seetouch/app/PasswordProtectionInstrumentedTest.kt`
- `seetouch/harness/nodes.py`
- `seetouch/device/android_native/controller.py`
- `seetouch/core/popups.py`
- `seetouch/core/runner.py`
- `seetouch/reasoning/prompts.py`
- `tests/unit/test_harness_nodes.py`
- `tests/unit/test_execution_result.py`

Android 专项验证空框提示、输入与提示同文、替换为“英伟达”三种状态。Python 回归验证提示与真实文字的签名差异、密码隐藏、解析兼容和无效果长按后的替换提示。

## #67 确认规则的记录范围

r8 到 r9 的 `seetouch/safety/guard.py` 完全一致，本次没有独立确认规则代码修改。r9 的输入引导让模型直接替换文本，减少绕入长按和退格路径。#67 可补充关联现场与后续真实任务结果，当前不能将其写为确认规则已经修复。

## 提交组织和验收状态

`SeeTouchAccessibilityService.kt` 同时包含 #102 与 #96 改动，建议采用一个实际集成提交关联两个 Issue，连同各自接口、解析和测试一起提交，避免中间状态不完整。版本信息 `release/version.properties` 一并更新。建议提交主题为 `fix(android): keep launch scans on the current window and distinguish search hints (#102, #96)`。完整 14 文件列表及 SHA-256 见 `r9-source-change-manifest.json`。

现有构建回执显示 JVM 163 项、0 失败、0 错误、1 项跳过，Lint 50 个警告、0 错误。专用 Android 14 模拟器的合并专项 9/9 通过，安装包哈希与本次核对的 APK 一致。专项包含已知未派发输入失败、结果不明重复阻止、批准浮窗交还、恢复后措辞变化批准复用、通知栏保护、普通搜索、密码元数据隐藏、hint/真实输入区分和本地化应用名。

B 站到微信的真实在线任务尚未完成，本记录不包含该端到端任务的通过结论。
