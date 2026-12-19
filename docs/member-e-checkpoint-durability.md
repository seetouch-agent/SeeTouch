# 检查点写入可靠性：当前实现与验证入口

当前候选为 `work/seetouch-member-e-next/source-bbf28825`，基于 main `bbf288255a43298aac2f0c3a2c7a53fb68f7bfd9`。保留上游节点辅助与OPEN未安装反馈；E的失败收口及历史恢复保留 `ui_nodes_read`、`node_assist_used`。五项组合回归已加入原故障矩阵，当前共34项；相关14文件在现代及兼容SDK各278项通过。新证据见 `../evidence/rebase-bbf28825/checkpoint-freeze.json`，整体验证见[验收摘要](member-e-followup-validation.json)。后文2297轮次和源码摘要明确作为历史记录保留。

## 行为契约

| 边界 | 当前行为 | 调用兼容性 |
| --- | --- | --- |
| `Session.checkpoint()` | 返回本次保存的 `bool`；失败记录 `checkpoint_write_failed`，并在本执行 epoch 锁存 `checkpoint_failed` | 原来忽略返回值的调用继续成立；不向状态保存或 finally 抛异常 |
| `require_checkpoint()` | 已有写失败时抛 `CheckpointWriteError`；异常消息只含稳定阶段／代码 | 只在必须可靠的执行边界调用，不把所有保存机械改为异常 |
| `dispatch_started()` | 先保存只有 action_type／unknown 的写前记录，再允许 adapter；失败则回滚本次内存 inflight／新指纹并抛领域异常 | 保留更早的不确定记录和原有指纹；不会把本次提议动作写成已派发 |
| `dispatch_finished()`、`record_step()` | 保存真实结果后尝试清理 inflight；保存失败保留失败信号 | 不抛异常改写已发生的动作 |
| `mark_completed/mark_aborted/close_history()` | 检查点保存仍是尽力写入；原始完成／失败原因和外层异常不被清理错误覆盖 | 现有 Android finally 继续可用 |

写失败一经发生，本 epoch 不会因后续一次状态保存成功而继续派发。普通动作、自动关闭弹窗、目标应用单次重开都使用同一写前守卫。`Runner.start()` 在初始／恢复元数据无法保存时完成历史终结与释放，再抛领域异常，阻止 Android 在 start 返回后执行初始 HOME。

## 返回结果如何解释

- 写前失败：终止原动作，`execution.dispatched=false`，不调用设备，不进入设备恢复回调。
- 动作已成功、其后检查点失败：返回原动作、原步号和 `execution_success=true`；trace／history 的 `execution.dispatched=true`、ledger 的 `ok` 保持。任务以 `checkpoint_write_failed` 收口，下一动作不执行。
- adapter 丢失响应：没有明确 `context.dispatched=false` 时保留 `dispatched=true` 的保守不确定记录及 `dispatch_result_unknown` 提示；`execution_success=false` 表示未得到成功结果，不能据此断言设备未执行。此规则覆盖有／无交互控制器以及弹窗设备仍 ready 的分支。
- 派发错误与结果检查点失败组合：按原动作／原步号立即收口，不追加一个虚构 WAIT，不新开恢复确认。下一步尚未派发的保存失败也不会重复返回上一成功步骤。
- 已经完成或终止的任务，其终态检查点失败仍保留原 `completed`／终止原因，并同时报告 `history_status=partial`、`history_error` 含 `checkpoint_write_failed`。执行结果与存储健康分别可见。

非终态因检查点失败结束时，`RunResult.aborted_reason` 和 `reason_code` 均为 `checkpoint_write_failed`。领域异常和历史错误日志不输出原始历史手机号、邮箱或凭据。

## 旧检查点与恢复

沿用原有 v1 schema 和临时文件、flush、fsync、原子 replace。保存失败时旧 checkpoint 可以仍然存在，不能把它误当作最新状态。现有恢复入口同时检查 HistoryStore：历史已经 COMPLETED／STOPPED／ABORTED 时，旧 RUNNING 检查点也不允许恢复。

若进程在终态历史提交前退出，旧检查点可能仍可恢复。恢复创建新 task_id／epoch，复制已记录步骤作为历史上下文；即使 checkpoint 落后，已记录真实执行结果也不会被当作待执行命令。只携带白名单 inflight 元数据 `action_type/dispatched`，不携带旧参数、预测或批准；在新观察前再次退出，下一次恢复仍能看到不确定动作警告。敏感动作必须重新确认，旧指纹仅用于重复提醒。

检查点与历史都不可写时，系统不能保证持久终态或精确还原设备结果；只保留已有记录并停止新派发，不声称撤销动作，也不自动重放。恢复必须先重新观察当前界面，这不等于已经核实某个不确定副作用的业务结果。

## Android 共用路径与停止边界

Android `seetouchapp/task_entry.py` 导入同一核心 Runner／Session；`android/app/build.gradle.kts` 从仓库根 `seetouch/` 同步到 Chaquopy 源目录，无第二套检查点实现。本次 host bridge 测试实际经过该入口，验证初始化失败不调用 HOME，动作后的保存失败返回真实的部分存储结果；它不是 APK／设备验收。

总控分配的两处停止修复也在 Runner：目标应用重开先检查停止，再检查重开次数；重试等待按最多 0.25 秒分片，保留未中断时的总等待时长，在停止后不等待完自定义 30 秒。RecoveryPolicy 的有限值校验及其新测试由恢复方向维护。

## 旧2297候选的验证与证据

本组证据入口为 `../evidence/checkpoint/`（相对于 `source`），交接入口为 `../coordination/checkpoint.md`。`run_checks.py` 每轮保存完整命令、工作目录、实际子进程 PID、起止时间、源码前后 SHA256、退出码、stdout／stderr；pytest 另有 JUnit 和独立 basetemp。所有用例使用合成设备、模型和本地临时存储。

| 轮次 | 结果 | 作用与限制 |
| --- | --- | --- |
| `faults-r05` | 29 passed / 8.75s，PID 89160，源码前后稳定 | 写前／写后／原子写失败、未知／拒发、终态、finally、旧检查点、多次恢复、弹窗、重开、Android bridge；之后只补提示和先记录错误再检查控制的顺序 |
| `final-modern-r06` | 236 passed / 82.27s，PID 70188，exit 0 | 最终冻结核心，现代 SDK；源码变化仅其他方向文档／设备 harness，与本轮导入核心无关 |
| `final-compat-r06` | 236 passed / 72.03s，PID 53772，exit 0 | Android 兼容 SDK，同一 236 项集合；源码变化仅其他方向设备 harness 测试，冻结核心与本轮导入测试未变 |
| `execution-contract-modern-r07` | 45 passed / 16.26s，PID 11404，exit 0，源码稳定 | 原执行结果文件及本组 29 项故障矩阵；仅测试契约修正，无产品源码变动 |
| `execution-contract-compat-r07` | 45 passed / 16.19s，PID 88624，exit 0，源码稳定 | 与现代环境相同集合，Android 兼容 SDK |

早期日志保留以说明修复过程：`regression-r01.log` 为 107 passed／1 failed，暴露弹窗成功派发后误用 unknown 的时序问题；`popup-regression-r02.log` 已针对性复验 2 passed。`faults-r01.log` 含测试 fixture 格式与 Android wrapper 断言误设，修正后进入 r02；r02 的唯一联测失败是恢复方向原先要求等待满一秒的断言，已由该方向调整为验证及时停止。`related-*-r04` 为后续分支修正前的过程回归，不替代 final-r06。

总控随后运行完整 unit，在 `evidence/review/final-modern-r01` 得到 949 passed／1 skipped／1 failed；唯一失败为旧执行结果测试以裸 `DeviceError("gesture rejected")` 断言未派发。该夹具没有提供结构化拒发证据，而共享恢复契约明确要求 `context.dispatched=False` 才能确认未派发。此次仅把该测试改为同一句错误文本下的 `{}`（未知派发）与 `{"dispatched": False}`（明确拒发）双用例：共同保持原 CLICK、失败状态和执行失败结果，分别验证派发标记、模型历史与未知提示。没有把原断言直接改成 True，也未改产品核心／APK。r07 为针对性回归，不能替代修正后的完整 unit 重跑。

复现单独故障矩阵（PowerShell；约 10 秒；pytest 失败或 300 秒上限即停止并看日志）：

```powershell
Set-Location 'D:\02_Lessons\软件工程\work\seetouch-member-e-next\source'
$checkpointPython = 'D:\02_Lessons\软件工程\work\seetouch-screen-off-20261027\seetouch-main\.venv312\Scripts\python.exe'
$checkpointRun = 'manual-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $checkpointPython -X utf8 '..\evidence\checkpoint\run_checks.py' $checkpointRun $checkpointPython -X utf8 -m pytest tests/unit/test_checkpoint_durability.py -q -p no:cacheprovider --basetemp "../evidence/checkpoint/$checkpointRun/tmp" --junitxml "../evidence/checkpoint/$checkpointRun/junit.xml"
```

成功信号为 pytest 29 passed、run.json 的 exit_code=0；对照 source-before／source-after，确认核心源码匹配。更完整的相关回归命令直接保存于 final-r06 的 run.json，无需重新拼接。

## 旧2297冻结范围与后续集成

冻结产品源码 SHA256：

- `seetouch/core/session.py`：`6e3f7b81a6b90c451393f069717d7ac3ec371bd5da240c5ac341ca344306a328`
- `seetouch/core/runner.py`：`ad2d155f31fe72a9f7499f7eae6c72cf4518dafca212354fcec33c732942b0ed`

Ruff 和本组 `git diff --check` 已通过。整体 unit、覆盖门禁、APK 构建／模拟器验收由总控及对应方向集成；本组未执行 #58 整体评测、访问录课／录播／云课堂、推送或合并历史，也未修改其他方向独占文件。以上单元与 host bridge 结果支持故障处理契约，不证明真机／产品验收完成。
