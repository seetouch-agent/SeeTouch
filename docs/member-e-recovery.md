# E：执行中断、设备故障与进程恢复

本模块在现有 Runner、ExecutionControl、C 的屏幕安全门和 D 的 HistoryStore 上实现恢复。Android 仍是任务状态与 revision 的权威拥有者；Python 不在后台自行解除暂停。没有控制或交互能力的旧 CLI 入口保留有界失败行为，不假装已经恢复。

## 运行接口

原有 `Runner.start(task)`、`step()`、`run(task)` 继续可用。新增：

```python
runner.start(Task(instruction, task_id=new_id), resume_from=source_id)
# 或 runner.run(Task(instruction, task_id=new_id), resume_from=source_id)
```

恢复必须使用不同的 task_id 和新 epoch。调用者可使用用户重新确认的指令；空指令才回退到已脱敏的原目标。Android 通过当前 AppSettings 重建模型配置，checkpoint 不保存 API Key 或旧模型配置。活动任务、已完成任务、已终止任务和普通终止失败不能作为恢复源。

`ExecutionControl(state_reader, pause_request=callback)` 的回调接收：

```json
{"type":"recovery_pause","category":"accessibility_unavailable",
 "reason":"无障碍服务不可用，请重新启用服务后继续。",
 "failures":1,"grace_seconds":10.0,"retryable":true,
 "auto_resume":false,"dispatch_unknown":false}
```

回调必须同步让控制读取接口返回非 running 状态；未确认暂停会停止执行，不继续派发。用户点击继续产生新 revision，Runner 重新检查服务、屏幕安全状态并重新截图。停止优先于继续。修改认证配置时，Android 使用“保存恢复点并重新配置”退出旧 worker，随后以当前配置新建恢复任务。

## 故障与恢复策略

- `classify_device_failure()` 提供共享类别：设备断连、无障碍不可用、截图失败、手势失败和目标应用崩溃/ANR。兼容旧错误的文本分类只在本地使用，用户提示采用固定理由。
- 已知设备断连提供 10 秒重连宽限。宽限中只重新观察，不重放模型动作；恢复连接后继续采集新帧。超过宽限仍不可用则暂停。
- PC 适配器先通过公开的 ADB `get_state()` 检查连接，离线、bootloader 或连接异常进入上述宽限，避免断连被先误归为未知界面接管。连接正常不代表界面安全，原有完整 UI 检查与 unknown 接管继续执行。组合测试运行真实 AndroidController 与 Runner，只替换 transport 边界。
- 连接可能在首次检查与 UI 读取之间断开。因此 unknown 即将转人工接管时再次检查公开连接状态：确认断连才进入恢复策略，仍连接的 unknown 继续人工接管。来自最终设备门的 `ScreenCheckRequired` 同样保留状态，不能误写成敏感页。可恢复控制入口中，ADB 请求返回丢失且确认断连时，记录派发结果不确定并立即暂停；已经尝试的步骤仍占预算。弹窗派发后的中断也保留 execution 事件，不自动重复未确认的关闭操作。
- 截图失败、明确未派发的手势失败连续三次后暂停。无障碍服务明确不可用直接暂停。派发后的结果不确定时立即暂停并要求核对，优先于三次阈值。
- 可重试模型错误最多重试三次；用尽重试后暂停。认证与额度错误不自动重试。网络恢复、通话结束或服务重新启用均不自行解除暂停；用户继续后重新观察。无控制能力的入口明确终止。
- FR-EXC-07 同时处理崩溃、ANR、加载失败和网络错误页。加载错误要求结构化 UI 中有明确错误消息，并有可点击重试控件或错误页资源标记；普通任务文字或网络教程不作为故障。使用已观察到的目标包名，每个目标最多重新打开一次，次数跨进程保留。重新观察时向模型说明故障及重开原因，不重放旧操作。持续加载错误返回 `target_app_load_failed`；原崩溃/ANR重开失败沿用 `target_app_recovery_failed`。不承诺识别所有第三方自绘错误页。
- 步数、超时和 token 预算在新预测/派发前再次检查。故障已经占用的步骤不因恢复而获得额外预算；预算终止保留原故障轨迹。
- PC 与 Native 适配器每次读取当前尺寸，不复用任务首帧尺寸，支持尺寸变化后的坐标换算。真实设备兼容性结论不由离线参数测试替代。

## checkpoint、历史与未知副作用

`runs/<task_id>/checkpoint.json` 使用原子替换，包含版本、目标、步数上限、epoch、父任务、状态、原因、当前步号、更新时间、最小 inflight 标记和已派发敏感操作的哈希指纹。它不保存候选模型输出、动作参数、授权、API Key 或配置。历史步骤与交互仍由已有 SQLite 和 trace 保存，不引入第二套历史数据库。

`load_resume_checkpoint(runs_dir, task_id)` 返回 `ResumeCheckpoint`；`list_resume_checkpoints(runs_dir)` 提供可恢复列表。Android 的列表还排除正在保存或受保护的任务。

调用设备动作前先写入 `inflight.dispatched="unknown"`。进程在派发与完整轨迹之间消失时，恢复不会自动调用这个动作。新 run 仅复制已保存步骤作为上下文，复制行带 `historical_context=true`、新 epoch 和 parent_task_id，统计本次派发时应排除这些历史行。旧确认事件和旧候选决策不作为运行状态恢复。

原中断原因、已有历史、未知派发提示经过同一 Session 隐私处理后进入恢复后的实际模型输入。已保存的非凭据追问答案重新加入目标补充，继续沿子任务保存；确认事件和授权不作为补充恢复。敏感操作指纹跨恢复保留，再次提出同一目标操作时必须重新确认，并显示重复副作用提醒；指纹不是已执行成功的证明。已观察的目标包名和一次重开消耗也保存在 checkpoint 中，进程重建不会重置重开次数。

正常用户停止仍是 STOPPED。控制接口传 `restart_requested=true` 时，Python 将停止边界保存为 INTERRUPTED，保留可恢复源，避免把重新配置误作用户永久终止。仍运行的任务受 HistoryStore 活动保护，不允许克隆恢复。

## 安全与验证边界

安全检查仍区分 clear、sensitive、unknown；恢复、重开目标应用和最终动作派发不会绕过 C 的检查。产品 SafetyPolicy 在任务开始、OPEN 和前台支付应用边界执行。测试使用实际 Runner、Guard、控制器适配器和临时 HistoryStore，设备与模型均为可控替身。

`tests/unit/test_recovery.py` 覆盖断连宽限、连续失败、未知派发、模型故障、停止、一次重开、进程重建、活动保护、预算、输入上下文、重复确认和尺寸变化。原有执行控制、密码保护、历史存储与业务回归一同运行。测试与覆盖率结果以仓库 CI 或交付证据中的实际报告为准；构建和离线测试不代表真实设备或完整业务验收。

Android 固定的 OpenAI 1.30 / Pydantic 1 会把额外的 `prompt_tokens_details` 保留为字典；较新 SDK 将其解析成对象。缓存 token 统计同时接受两种形状，不把旧 SDK 的真实缓存命中误记为零。`test_prefix_cache.py` 使用合成响应及 MockTransport 验证，测试不访问模型服务。
