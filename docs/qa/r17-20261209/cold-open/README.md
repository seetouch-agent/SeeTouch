# r17 明确 OPEN 冷启动补测

本阶段绑定 `task_1796820743_1a332c`，是独立的冷 OPEN／搜索／滚动补测，**不是第二个完整跨应用场景**。APK 为 `1.8.0-qa.90.99.r17`，SHA-256 `d9bc923610b500ef9fccdbec5c0a6a14f9cc37ef4dcbd690e18de36acdbb8732`，与上层已冻结构建一致；本次归档没有重跑测试或操作设备。

既有冷启动前记录显示 `tv.danmaku.bili` 进程不存在。模型首步实际为 OPEN，一次批准后 HOME 窗口及启动组件校验一致、派发接受，随后第 2 步在 B 站独立 CLICK 成功且页面变化。任务共 7 步、7 次 HTTP 200，最终 COMPLETED、历史已保存；未记录接管、暂停或批准失效，唯一人工记录是正常的本次 OPEN 批准。

[launch-log.json](launch-log.json) 的已选原始行记录启动于 12:52:58.881Z、显示于 12:53:02.892Z，随后安全扫描 `first=no_root final=clear window=716 ms=14478`。**14.478 秒是完整安全扫描日志自身的耗时字段**；回执另有 OPEN 执行 latency 11227ms，二者不混为同一计时，也不作为任务总耗时。记录是选取日志行，不是完整系统跟踪，不能据此倒推 r16 当时已发生扫描乱序。

第 6 步实际派发一次 SCROLL、回执 effect=changed；[step_006.png](step_006.png) 与 [step_007.png](step_007.png) 是模型输入的滚动前后原图，已目视核对：上方账号／直播区域移出，广告及黄仁勋视频等后续条目上移。两图没有接管卡片。[first-action.png](first-action.png) 是执行前正常 OPEN 确认卡，保留与滚动图的阶段区别，不当作复发故障。

- [receipt.json](receipt.json)、[supplemental-pass.json](supplemental-pass.json)、[phase-result.json](phase-result.json)：实际轨迹、原补测判据及核对范围。
- [cold-before.json](cold-before.json)、[task.json](task.json)、[goal.txt](goal.txt)、[operator.jsonl](operator.jsonl)：冷启动前提、任务和唯一正常批准记录。
- [observer-capture-manifest.json](observer-capture-manifest.json)：滚动对照帧及回执的独立冻结时间与哈希。[capture-manifest.json](capture-manifest.json) 记录本阶段复制时点；不把复制时间当作执行时间。
- [cold-open-evidence-bytes.zip](cold-open-evidence-bytes.zip)：10 份 JSON、JSONL 及任务文字原字节，SHA-256 `6b9f31745f57dceff9ef837bde5168a716829f789a10601796399a8148c9b0dd`；PNG 不改动，逐项哈希见 [publication-integrity.json](publication-integrity.json)。文本接口若统一换行，以 ZIP 内字节为准。

该补测不验证 Notally 持久化、通知仪器专项或设备矩阵，不作整包无问题结论。完整跨应用阶段另存，不修改上层主 dossier。#110 正文仍不支持，#90 原修复归属保持不变。
