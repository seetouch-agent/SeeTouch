# r19 明确 OPEN 冷启动与滚动补测

本阶段绑定 `task_1796825548_6fead1`，APK 为 `1.8.0-qa.90.99.r19`、code 29，SHA-256 `50c8a9c69dd3982147ca92aa9bebae26764e5161c07866d0913815b705b8e6c1`，与[构建核验](../verification.json)一致。它是同一 B 站搜索场景的冷 OPEN／搜索／滚动分支补测，**不是第二个完整跨应用场景**。归档仅复制并核对既有文件，没有重新执行测试或操作设备。

现有 [cold-before.json](cold-before.json) 记录目标 `tv.danmaku.bili` 的 `process_absent=true`。本材料没有该次 pid 命令原输出或完整启动系统日志，因此只保留这个已记录的冷启动前提。首步实际 OPEN，一次正常批准后，HOME 窗口和组件校验一致、派发接受，OPEN 回执为 verified、latency **6002ms**。第 2 步等待开屏倒计时，第 3 步已在 B 站独立 CLICK，前后台均为目标包，effect=changed。6002ms 是 OPEN 执行字段，不是总耗时或完整扫描耗时。

任务共 7 步，实际动作依次为 OPEN、WAIT、CLICK、TYPE、CLICK、SCROLL、COMPLETE；6 次 HTTP 均为 200，最终 COMPLETED、历史已保存。原 [operator.jsonl](operator.jsonl) 同时保留了任务前返回入口操作（14:11:55Z）及正常批准（14:12:58Z）；没有意外接管恢复，**不宣称零人工输入**。唯一确认事件是本次跨应用 OPEN，没有接管、暂停或批准失效。

已目视核对原图：[step_006.png](step_006.png) 为滚动前，上方有 NVDA 视频、GeForce 账号横排和 18kW 条目；[step_007.png](step_007.png) 为滚动后，账号区域移到视口上方，18kW 条目及后续图文／课堂／视频上移可见。第 6 步 SCROLL 回执为 dispatched=true、effect=changed。缩略图也从占位加载为图片，不能把全部像素变化都归于滚动。两帧都没有接管卡。[approval-candidate.png](approval-candidate.png) 是操作前正常 OPEN 确认卡，与复发故障分开。

- [receipt.json](receipt.json)、[supplemental-pass.json](supplemental-pass.json)、[phase-result.json](phase-result.json)：完整既有回执、原判据及本次逐项核对。
- [task.json](task.json)、[goal.txt](goal.txt)、[cold-before.json](cold-before.json)、[operator.jsonl](operator.jsonl)：任务、前提和操作边界。
- [observer-capture-manifest.json](observer-capture-manifest.json)、[capture-manifest.json](capture-manifest.json)：原回执独立冻结和本次复制的时点、mtime、SHA；文件导出／复制时间不当作模型执行时间。
- [cold-open-evidence-bytes.zip](cold-open-evidence-bytes.zip)：9 份 JSON、JSONL 和任务文字原字节，SHA-256 `f0efe733a25f0155737fcd334703fa13f4875c21986404566a3b0d57a20f1816`。PNG 不改动，逐项校验见 [publication-integrity.json](publication-integrity.json)。文本接口若改变换行，以 ZIP 中的原字节为准。

本补测不验证 Notally 持久化、通知仪器专项或设备矩阵，不得据此判断整包无问题。r19 仍有已复现的 [#113 视频身份反例](../identity-counterexample/README.md)，本补测不覆盖、推翻或关闭它；后续修复包需另行验证。主跨应用实测另见[实际任务材料](../real-task/README.md)，#90 原修复归属保留，#110 正文限制不变。
