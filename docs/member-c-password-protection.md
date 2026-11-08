# #13 密码框识别与硬保护

魏余昊，成员 C，2026-10-29。基线 `feaabc9`，本地分支 `feature/c-password-hard-protection`。对应 FR-INT-04 / FR-SEC-06。此说明用于代码和公共接口评审，正式验收以实际设备证据及团队评审为准。

## 行为

- 发现密码控件时，在截图、模型请求和自动操作前进入既有 TAKE_OVER。提示为：**检测到密码输入，请在目标应用中手动完成验证。进入普通页面后，点击“继续”。**
- 无法读取、读取异常、空层次、缺失子节点或扫描超过上限，均为 `unknown`，停止当前自动步骤并要求人工检查；不会将检查失败当作没有密码框。
- 模型要求通过 ASK_USER 输入密码或验证码时改为 TAKE_OVER，不显示凭据填写卡片。
- “继续”会丢弃旧预测并重新观察。仍在密码页会再次接管；停止后的继续、旧确认和晚到结果不能恢复自动操作。沿用 ExecutionControl / TaskControl 的轮次和任务生命周期，不新增任务状态机。
- 已派发动作引出密码页、暂停、停止或轮次变化时，保留真实派发记录，效果为 `not_checked`，不继续回读，不为了补日志重复动作。

## 最小接口变更

| 接口 | 约定 |
| --- | --- |
| `UiNode.password` | 默认 false，位于字段末尾；密码节点正文和描述清空，不作自动点击候选；签名区分普通/密码类型 |
| `uiNodes()` | 原九字段不变，只在 flags 中增补 `password`；新读取器兼容旧行 |
| `DeviceBridge.screenSafety()` | 新增只读方法，返回两项字符串数组：`status` 与固定 `reason`；status 为 clear / sensitive / unknown；不返回控件内容 |
| `controller.screen_safety()` | Python `ScreenSafety` 结果；生产 PC / Native 适配器均实现。调用异常、非法结果按 unknown 处理 |
| `ScreenCheckRequired` | 设备入口拒绝执行时传播给 Runner，复用接管回调；不触发应用启动或输入的降级重试 |
| PC `bind_control` / `set_control_revision` | 绑定既有 ExecutionControl，在读树后、设备派发前复查暂停/停止和轮次 |

旧开发/测试设备没有结构化方法时仍兼容原检测钩子与节点标志；这些替身的兼容模式不作为生产设备安全证明。新版 Native 适配器须与包含新 bridge 方法的 APK 一起交付，旧 APK 缺失方法会返回 unknown，不能静默放行。

## 设备入口与恢复

### Android Native

无障碍扫描复用 `SensitiveScreenDetector`，增加可测试的有界扫描器。除 `isPassword`，也识别文本、可见文本、Web 和数字密码 inputType；值不会进入节点输出。缺少根节点、子节点读取失败、深度超过 30 或节点超过 400 都按 unknown 处理。

任务入口允许 HOME 从 SeeTouch 自身窗口离开，派发前再次验证窗口仍属于自身；这只用于离开自身界面，不允许截图、输入或其他导航绕过检查。其他页面的 HOME 仍受完整检查。

最终截图、手势、全局导航和应用启动复用 `controlled` / `withDeviceAction`。扫描在控制锁外执行，避免长时间读树阻塞暂停；实际派发仍由原 TaskControl 锁及 expectedRevision 验证。文本输入在最终派发阶段重新定位焦点、刷新节点并验证密码类型；不复用扫描前的节点或改用其他输入框。

截图回调超时后不再接收位图；返回前重新校验敏感页和原工作线程轮次，拒绝时回收位图。Runner 在保存和请求模型前继续检查。已经派发且无法撤回的系统截图请求可能返回，但拒绝结果不会落盘或发送给模型。

### PC / uiautomator2

截图前后、点击/长按/滑动、输入、返回/主页和启动应用均有入口检查。XML 为空、无法解析或超出 1000 节点/32 层上限时转人工。输入前检查焦点信息；set_text 失败后不再 send_keys，避免重复操作或将内容送到变化后的焦点。

uiautomator2 的读树与输入是多个远程调用，不能承诺与任意应用界面变更构成原子事务。Native 的节点引用和任务派发锁也不能冻结其他应用界面。该实现提供多处重新检查，不宣称消除所有物理竞态。

## 读树开销

Runner 使用一次 `screen_safety` 扫描得出类型与完整性，不再为同一检查先调用 takeover_reason、再重复调用 ui_elements。不同边界（截图后、模型后、动作前、恢复后）仍重新检查，不跨页面或推理缓存“安全”。交互记录只保存 `screen_safety_check.status` 和 `latency_ms`，不保存扫描内容。

## 验证与复现

```powershell
$env:PYTHONUTF8 = '1'
.venv\Scripts\python.exe -m pytest tests/unit/test_password_hard_protection.py tests/unit/test_popup_runner.py tests/unit/test_long_press.py -q
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\python.exe -m ruff check seetouch tests/unit/test_password_hard_protection.py
```

Android：`:app:testDebugUnitTest :app:assembleDebug :app:assembleDebugAndroidTest`。

设备测试类 `PasswordProtectionInstrumentedTest` 使用仅打包进测试 APK 的独立 Activity，生成真实 Android 密码、数字密码、可见密码和普通搜索控件。通过实际 AccessibilityService / DeviceBridge / Chaquopy Runner 检查标志脱敏、原生入口拒绝、继续后重新观察和仍在密码页的再次接管。模型使用确定性替身，不调用真实模型服务。测试暂时启用 SeeTouch 无障碍服务，结束后恢复原无障碍设置。应在独立模拟器或专用测试手机执行，保留输出中的实际测试数、失败和扫描耗时，不把“测试 APK 构建通过”当成设备运行通过。

## 评审与边界

- B 核对节点标志、扫描上限、最终输入和应用启动；组长核对 Runner、异常传播与轮次；A 核对既有接管/继续入口；D/E 核对事件及设备证据。未另建数据库、模型框架或 CI。
- 识别范围是系统可访问的节点及原有固定凭据页规则，不包含所有自绘/游戏/Canvas 密码框或 OCR。没有可用节点时人工接管；存在普通节点但秘密完全未暴露类型/语义时仍可能无法识别，应手动接管。
- 密码值、验证码、真实账号不得用于测试或写入日志。测试 canary 仅为合成数据。
- 本地验证计数、设备型号、APK 哈希和报告索引在工作区本轮交付报告；不把本地实现自动视为 GitLab Issue 关闭或真机验收。


## 本轮实际验证（2026-10-29）

- Python 全量 **560 passed / 1 skipped**；安全子集三轮各 **125 passed**；Ruff / diff 检查通过。
- Android JVM **73 passed / 1 skipped**；Debug APK 和测试 APK 构建通过。
- Android 14 AOSP x86_64 / WHPX 独立模拟器，**7 项 instrumentation 全部通过**。有真实 Android 控件、无障碍服务、Native 桥和 Chaquopy Runner；模型为替身，未调用真实模型服务。
- 普通测试页连续 10 次扫描，经验 P50 约 **4.63 ms**、最大约 **15.23 ms**，仅说明该模拟器和简单测试页，不代表复杂页面或真机性能门槛。
- Python 与 JVM 的各 1 项跳过均涉及 Windows 符号链接环境条件，均未计入通过。真机验证未执行。
- 新增测试为 52 项 Python、12 项 JVM（含第一版本）和 7 项设备测试；全量回归计数包含队友及上游原有测试，不能全部算作个人新增贡献。


## #13 验收口径与提交说明（2026-10-30）

已重新从 GitLab 核对 #13 原文，验收标准只有三项：

| 议题要求 | 对应实现与证据 |
| --- | --- |
| 无障碍节点暴露 password 标志 | 九字段 flags、UiNode.password、PC/Native适配和结构化观测；Python元数据测试、UiNodeFlagsTest、真实Android密码/数字/可见密码控件测试 |
| 命中密码框时强制转人工接管 | Runner和原生派发入口检查，复用TAKE_OVER；截图/模型/输入前拦截、仍在密码页再次接管、进入普通页重新观察测试 |
| 有单测覆盖 | 新增52项Python、12项JVM，另有7项Android模拟器设备测试；实际回归结果见上一节 |

三项均已实现并测试，可按此范围提交团队评审。**真机测试未被 #13 列为硬性验收标准**；未做真机测试属于附加联调建议，不作为提交本议题的阻塞条件。模拟器设备测试使用模型替身，不宣称真实模型或整个SRS已验收。此前本地材料把“待真机验证”列为提交前置的表述在此更正。合入和议题关闭由团队评审流程决定。
