# 当前主线恢复契约隔离验收

本文件补充已有 [恢复说明](member-e-recovery.md)。当前候选基于 main `bbf288255a43298aac2f0c3a2c7a53fb68f7bfd9`，新组合相关14文件在两套SDK各278项通过，完整宿主及设备结果见[验收摘要](member-e-followup-validation.json)。后文227项轮次及源码摘要属于旧2297候选，保留为历史过程证据。尚未合并到远端main，本地合成git历史只用于diff，不可推送。

本轮只改 `seetouch/core/recovery.py`，新增 `tests/unit/test_recovery_contracts_current.py` 与本说明。`tests/unit/test_recovery.py` 保持原有覆盖。Runner/Session 的持久化修复和停止修复由 checkpoint 组拥有，其源码哈希与联合结果一并登记在本轮运行证据中。不涉及 #58 整套评测、录课、录播、云课堂、线上 Issue 状态或 MR 合并。

## 修改与已复现问题

`RecoveryPolicy` 现在拒绝 NaN、正负 Infinity 等非有限限值。原先的负数判断不能拦住 NaN/正 Infinity，可能导致断连宽限永不结束、连续失败阈值失效或非法等待。有限且合法的配置、默认 10 秒宽限、失败次数及安全门契约不变。

补测还发现：当一次重开次数已消耗，用户在再次读取故障期间停止，Runner 曾先按次数耗尽返回 `target_app_recovery_failed`。checkpoint 组已将控制 checkpoint 提到次数判断前；对应 crash/ANR 回归保留真实停止断言。该组还将重试等待分为至多 0.25 秒片段；本组用虚拟时钟检查 30 秒自定义重试等待能被停止中断，不在用户机器实际等待 30 秒。

进程恢复保留未知副作用的 `action_type/dispatched` 标记，帮助再次重启后继续提示结果不确定；该纯元数据不是可执行预测。测试同时确认不恢复动作参数或旧批准，并以新截图、新预测、新确认进行下一步。

## 隔离验收矩阵

测试使用实际 Runner、ExecutionControl、Guard、临时 HistoryStore 与 checkpoint 文件；设备、PC transport 和模型服务在 I/O 边界替换。`test_recovery.py` 中 PC 场景运行真实 AndroidController。表中 `原` 指既有文件，`新` 指 `test_recovery_contracts_current.py`。

| 工作项 | 可复跑测试 | 验证内容与边界 |
|---|---|---|
| #25 断连宽限 | 原 `test_real_pc_adapter_reconnects_within_grace_without_takeover`、`test_real_pc_adapter_disconnect_pauses_after_grace_then_fresh_capture` | offline/bootloader/连接异常均走宽限；10 秒后暂停；不在断连时读树、截图或推理。虚拟时钟不是实际 USB 故障测量。 |
| #25 人工继续 | 新 `test_pc_reconnect_does_not_release_an_acknowledged_pause` | 独立线程实际停在控制 gate；transport 恢复 ready 后仍 paused，显式继续才截图、推理；线程最终回收。 |
| #25 / #51 停止 | 新 `test_stop_during_pc_disconnect_grace_prevents_pause_and_capture`、`test_stop_interrupts_configured_long_recovery_delay` | 宽限或自定义长等待时停止立即收口，不再推理或派发，STOPPED 不进入可恢复列表。 |
| #50 不重放 | 原 `test_unknown_dispatch_is_not_replayed_on_continue`、`test_resume_new_epoch_copies_only_history_and_reobserves` | 已完成动作只进历史上下文，新 epoch 先观察；未知派发不按旧预测重试，trace 保留未知结果。 |
| #50 预算 | 原 `test_recovery_cannot_spend_a_second_step_or_overwrite_failed_trace`、`test_raw_adb_dispatch_error_retains_unknown_execution_and_step_budget` | 故障派发占用步数，恢复不得额外获得步骤或覆盖原失败轨迹。 |
| #51 过期批准 | 新 `test_process_resume_requires_new_confirmation_with_same_guard` | 复用同一 Guard，完成过的敏感动作再次提出仍需新确认且显示重复提醒；新确认拒绝后零点击。未知标记无参数，历史批准不成为新授权。 |
| #51 中断时的预测 | 新 `test_process_resume_discards_prediction_approved_at_interruption` | Python 接收 owner 的 paused→stopped/restart 累计事件快照，先前确认已返回但预测未派发；重建后重新截图/预测/确认，不能执行旧坐标或旧批准。此例不执行 Kotlin 控制器或真实事件传输。 |
| #51 运行态 | 原 `test_resume_preserves_user_facts_but_not_old_confirmation`、`test_active_task_cannot_be_resumed_or_listed`、`test_restart_requested_preserves_interrupted_history_not_stopped` | 显式用户答案可作事实恢复；活动 run 不可克隆；外部重启为 INTERRUPTED，普通停止仍终止。 |
| #52 一次重开 | 原 `test_target_crash_or_anr_reopens_at_most_once`；新 `test_reopen_limit_survives_new_device_and_changed_failure_category` | crash/ANR 一次重开；更换设备适配器实例、进程重建或故障类别变化不能重置同一目标的次数。 |
| #52 失败收口 | 新 `test_target_reopen_failure_is_terminal_and_never_retried` | 重开抛异常、前台不匹配、故障持续均 ABORTED，只有一次 open，后续零截图/推理；不提供再次恢复入口。 |
| #52 停止优先 | 新 `test_stop_during_target_reopen_prevents_observation_and_prediction`、`test_stop_during_second_target_fault_precedes_reopen_limit` | 初次重开中停止、已耗尽次数后再次故障时停止均为 user_stopped，不误报恢复失败。 |
| 安全门优先 | 新 `test_pc_reconnect_rechecks_screen_safety_before_capture`、`test_screen_safety_precedes_crash_or_anr_reopen`；原 `test_sensitive_screen_precedes_load_error_auto_reopen` | 恢复后 sensitive/unknown 均先 TAKE_OVER；crash/ANR/加载错误不能绕过安全门，不先重开、截图或推理。 |
| 配置有界 | 新 `test_nonfinite_recovery_limits_are_rejected_before_start` | grace/retry_delay/max_device_failures 的 NaN/Infinity 均在进入恢复循环前拒绝。 |

## 复跑方法和证据

工作目录：`D:\02_Lessons\软件工程\work\seetouch-member-e-next\source`。无需设备、账号、API Key 或联网。现有环境不带 pytest-timeout，证据包装器以标准库 subprocess 为整轮设置 300 秒上限；每轮唯一 basetemp，不清理其他组目录。

```powershell
$env:PYTHONUTF8 = '1'
python ..\evidence\recovery\run_tests.py recovery-contracts tests/unit/test_recovery.py tests/unit/test_recovery_contracts_current.py -q
```

正常预计 30–45 秒，成功信号为 pytest 全部通过和 `run.json.exit_code=0`。失败或超时即停止依赖该轮的验收结论，保留 `pytest.log`、`junit.xml`、`run.json` 及合成测试历史。每轮记录源码前后 SHA-256、真实 PID、UTC 起止时间、解释器及包版本，确认 import 指向本次 source；`source_changes_during_run` 若涉及被测模块，稳定后重跑。

默认包装器复用 `.venv312`（现代 SDK）。Android 兼容环境的复跑方式：

```powershell
$env:SEETOUCH_RECOVERY_PYTHON = 'D:\02_Lessons\软件工程\work\seetouch-member-e-full-20261103\evidence\android-python-venv02\Scripts\python.exe'
python ..\evidence\recovery\run_tests.py android-compatible-contracts tests/unit/test_recovery.py tests/unit/test_recovery_contracts_current.py -q
Remove-Item Env:SEETOUCH_RECOVERY_PYTHON
```

同一包装器可复跑本轮联合回归（约 75–110 秒，超时上限仍为 300 秒）：

```powershell
$recoveryTargets = @(
    'tests/unit/test_recovery.py'
    'tests/unit/test_recovery_contracts_current.py'
    'tests/unit/test_checkpoint_durability.py'
    'tests/unit/test_execution_control.py'
    'tests/unit/test_password_hard_protection.py'
    'tests/unit/test_history_session.py'
    'tests/unit/test_runner_resilience.py'
    'tests/integration/test_runner_with_mock_device.py'
)
python ..\evidence\recovery\run_tests.py joint-contracts @recoveryTargets -q
```

证据在 `../evidence/recovery/`，当前交接在 `../coordination/recovery.md`（以上相对于 source）。初次插件参数错误、测试导入错误和修复前业务失败均保留，不算通过。

### 最终稳定源码结果（2026-11-12）

| 环境 | 最终运行目录 | 结果 | pytest 用时 | 测试子进程 |
|---|---|---|---|---|
| Python 3.12.7 / OpenAI 3.37.0 / Pydantic 2.14.1 / Pillow 13.0.0 | `frozen-modern-0fd26259` | 227 passed，0 failed / skipped | 73.78 秒 | PID 47032，已结束 |
| Python 3.12.7 / OpenAI 1.30.0 / Pydantic 1.10.22 / Pillow 11.0.0 | `frozen-compat-db31e18b` | 227 passed，0 failed / skipped | 74.11 秒 | PID 43168，已结束 |

两轮各包含原恢复 75 项、新恢复 30 项、checkpoint 29 项、执行控制 14 项、密码保护 52 项、历史 14 项、Runner 韧性 6 项和 mock 集成 7 项。`run.json` 确认本轮 source import、运行期间源码无变化，最终输入哈希与当前文件一致。独立线程均已 join，无遗留测试子进程。Ruff 与本组 diff 空白检查也通过，见 `static-checks.json`。

核心输入 SHA-256：

```text
recovery.py 6ab06445c998b30c5cde22e3b11d0fd017d91624177906f7675c500fbbc59e7d
runner.py   ad2d155f31fe72a9f7499f7eae6c72cf4518dafca212354fcec33c732942b0ed
session.py  6e3f7b81a6b90c451393f069717d7ac3ec371bd5da240c5ac341ca344306a328
```

`summary.json` 为机器可读总表；可从 source 运行 `python ..\evidence\recovery\summarize_final.py frozen-modern-0fd26259 frozen-compat-db31e18b` 重新核对最终输入、JUnit 数量和结果。较早的 222 / 227 通过轮次伴随之后或期间的 Runner 改动，仅保留作过程证据，最终结论以上述冻结轮次为准。

## 设备组接续与未证明事项

以下交设备组使用本轮源码构建的 APK / PC 适配器实际验证，并把机型、系统、应用版本、复现动作、时间戳、trace/checkpoint 与结果关联起来。本轮按总控范围先在专用模拟器验证可执行部分并交付物理设备协议，不等待连接手机；实际 USB 和多厂商结果保留为后续设备验证项：

1. PC 在读取、截图、派发期间断开 USB/ADB，分别在 10 秒宽限内、宽限外重连；暂停后连接恢复不能自行继续；检查未知派发未被重放。
2. 在一次已完成动作后以及确认已返回但未派发时回收本应用进程；恢复必须新 epoch、新截图、新确认；已完成动作不重放，未知副作用仍提示待核对。比较恢复历史和当前物理效果。
3. 在专用目标应用制造 crash/ANR、重开失败及故障持续，核对同目标最多一次重开，跨进程不重置；停止及 sensitive/unknown 页面始终优先。

隔离通过只能证明上述受控输入下的代码契约，不证明真实进程回收/USB/Android 系统对话框识别、多厂商兼容、成功率、P95 或崩溃率。当前 crash/ANR 识别仍使用 UI 文本关键词，普通内容包含相同短语也可能误判；这不是本轮通过结果能排除的风险，实际系统对话框与负例需单独验证。当前未修改该识别算法，也不据此声明 #52 产品验收完成。
