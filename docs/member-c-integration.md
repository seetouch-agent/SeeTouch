# 成员 C：交互安全与队友代码兼容集成

魏余昊｜2026-10-26｜`feature/c-interaction-safety`

对应需求：FR-INT-01～04、FR-SEC-01～03、FR-SEC-06、IR-04、IR-05。

## 合并来源与贡献

| 来源 | 提交 | 本次处理 |
| --- | --- | --- |
| 组长主线 | `37468737e8d5bcf787bbfe2a0b092a8c4e3d8e9b` | 保留 Harness 的观测、落点校准、输入固定、上下文压缩、账本、预算及 LONG_PRESS |
| 成员 B 功能分支 | `9863f90c3d501667ae3fe1dc9355931a11669b8d`，`feat/action-result-validation` | 保留 ActionResult、界面效果校验、焦点输入回读及原有测试 |
| 成员 C 本地实现 | `53fef9e` | 提交交互确认、接管、控制屏障及凭据保护增量 |
| 主线兼容合并 | `c4be870` | 解决 Runner、PC 控制器冲突，适配结构化观测与最终落点 |
| 成员 B 兼容合并 | `d7b5f2a` | 适配新执行结果与回读入口，新增 10 项跨模块测试 |

本功能分支包含尚独立于上述主线的 B 分支提交。MR 审阅时须同时核对这项依赖；B 的原始实现保留作者，不计作成员 C 独立开发。若 B 先合入，Git 可识别共同提交；若通过 squash 合入，需再次核对差异，不能直接假定依赖已经消失。主线不由本次操作直接更新。

## 兼容规则

1. **先校准，再确认。** CLICK / LONG_PRESS 使用 Harness 得到的最终目标判断风险，用户确认展示的坐标与真实派发一致。同意后重新读取目标上下文，发生变化则重新观察，不复用旧确认。
2. **观测也遵守隐私边界。** 结构化节点过滤密码文本和描述；PC XML 的 password 属性传递到过滤器，SeeTouch 自身和系统控制窗口不进入模型可操作节点。原有凭据页截图前接管继续保留。
3. **新效果回读受用户控制。** 已派发的动作允许保留真实返回；用户暂停、停止或接管后不再读取执行后的 UI / 焦点内容。该步骤记录 `dispatched=true, effect=not_checked`，不假称已撤回动作。Android 焦点回读沿用 TaskControl 派发屏障，并拒绝读取密码字段。
4. **新数据链路继续脱敏。** Session 在内存历史和落盘前清洗结构化 execution_result；主人的回答进入 PinnedInputs / 后续模型前清洗，notes 进入账本前清洗。模型配置中的 API key 加入当前任务的已知秘密集合，设备错误及整个步骤日志沿用同一脱敏过滤器。
5. **保留队友协议。** Runner 同时接受 Harness 参数和 `validate_effects`；CLI 保留各自配置，`SEETOUCH_VALIDATE_EFFECTS=0` 仍能关闭额外效果采样。Guard 的 `ui_context` 是可选参数，StepRecord 的执行结果保持 B 的结构。不新建执行引擎、数据库或状态机。

## 验证结果

| 检查 | 本轮结果 |
| --- | --- |
| Python 全量 `tests/` | 401 passed；1 条既有 Gemini SDK 弃用警告 |
| 交互、安全、控制及新集成子集 | 连续三轮各 73 passed |
| Ruff：产品 Python 及成员 C 测试 | passed |
| Android JVM | 45 tests；0 failures / errors / skipped |
| Android Debug APK | `:app:assembleDebug` 成功 |
| 浏览器 + Mock 模型 / 设备 | 本地静态资源、选项回答、接管恢复、确认截图、默认拒绝焦点、真实点击批准、完成和无 JS 错误均通过 |
| Git diff 空白检查 | passed |

新增测试 `tests/unit/test_member_c_harness_integration.py` 展开为 10 项。测试用假模型与假设备，不调用真实模型服务，不证明实际手机或业务任务已成功。原有队友测试保留，没有通过删除或跳过测试规避冲突。

### 复现

```powershell
$env:PYTHONUTF8 = '1'
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\python.exe -m ruff check seetouch tests/unit/test_member_c_harness_integration.py
# 使用仓库既有 Android 环境与 Gradle；Windows 中文路径可临时使用 SUBST
gradle -p android :app:testDebugUnitTest :app:assembleDebug --console=plain
```

交互演示运行方法见 [交付说明](member-c-delivery.md#4-如何运行)。测试 XML、日志、截图、源码差异包及 APK 保存在个人工作区 `artifacts/`，不将调试包或原始轨迹提交到 Git。源码差异包以 `origin/main` 为比较基线，需要该基线才能复原完整工程。

## 合入前协作检查与剩余验证

- 组长核对 Runner / Harness / PinnedInputs 兼容规则，B 核对 grounded target 与 focusedText / ActionResult，A 核对现有交互编号和设置入口，D 核对历史结构及脱敏字段，E 复用本轮测试。
- 系统语音、通知与浮窗、旋转、锁屏 / 来电、自绘或缺失节点界面，以及实际控制响应时延，仍需 A / B / E 联合真机验证。
- 凭据保护不修改图片像素；依赖截图前接管及设备识别能力。文本脱敏不能识别所有任意秘密，也不清理旧版本已经保存的数据。
- 本 MR 提供可审查、可构建的兼容版本；未宣布 SRS 全系统验收通过。
