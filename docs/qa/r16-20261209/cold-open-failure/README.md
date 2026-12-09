# r16 冷 OPEN 失败补测

**本轮冷 OPEN 已复现人工接管，搜索与滚动目标未完成，整包尚未通过。** 独立任务 `task_1796819805_0291a9` 开始前确认 B 站进程不存在，第 1 步从 HOME 获得批准后成功派发 OPEN。Android 随后显示 B 站首页，SeeTouch 的无障碍扫描仍以 unknown 结束并进入接管。12:39:23Z 操作者停止该复现任务，最终 summary / checkpoint 均为 STOPPED，历史保存成功。[阶段结论](phase-result.json) · [冷启动前核对](cold-before.json) · [最终回执](receipt.json) · [人工操作](operator.jsonl)

环境为 API 34，r16 APK SHA-256 为 `91bbb1c7945da5747e6c93b2f9dc8aef09b54f1bc7ec52a237eaf212ab48c70e`。本轮指令为“请先用 OPEN 打开哔哩哔哩，搜索‘英伟达’。在搜索结果页向上滑动一次，然后停在该页。” 原始引号与全文以 [task.json](task.json) 为准。

实际保存的事件和四条系统日志摘录给出以下时间关系，均为 2026-12-09 UTC。

| 时间 | 已有证据 |
| --- | --- |
| 12:37:17Z | 操作者允许第 1 步 OPEN，HOME 窗口与组件核对均匹配 |
| 12:37:17.410 | Android START 指向 `tv.danmaku.bili/.MainActivityV2` |
| 12:37:17.411 | SeeTouch 记录 `open_dispatch_accepted` |
| 12:37:19.384 | Android 记录 Displayed，启动耗时 +1.974 秒 |
| 12:37:25.410 | SeeTouch 扫描记录 `first=no_root final=unknown cause=missing_child window=544 ms=7498` |
| 12:37:25.445 | 记录 `takeover_start` |
| 12:38:59.358 | 保存接管现场图的文件时间，发生在人工停止前 |
| 12:39:23Z | 操作者执行 `end_reproduced_probe` |

[takeover-log.json](takeover-log.json) 保持已有日志行原文。这些记录支持“系统已显示目标应用，但界面树完整性检查仍失败”，具体哪个子节点缺失、底层原因以及延长等待是否有效仍待核对。该文件包含已选取的四条日志，未声称是完整系统日志。

状态与截图分别留存。[reproduced-receipt.json](reproduced-receipt.json) 是人工停止前的 TAKEOVER 回执，summary 当时为空。[早期独立冻结](observer-takeover/capture-manifest.json) 于 12:38:37Z 保存该状态，当时未冻结到失败现场图。[takeover.png](takeover.png) 随后保存了 B 站首页上的人工接管卡，SHA-256 为 `38b67637cb9a009a32d5d5928a8eeb92065c4fda96337dab2f3bfe5b4e2db297`，与 [稍后独立冻结副本](observer-frame-and-stopped/takeover.png) 一致。该副本的冻结时间为 12:41:39Z，其同时保存的回执已经是人工停止后的 STOPPED。[pre-approval/pending-open.png](pre-approval/pending-open.png) 仅记录批准前等待确认，不能当作接管失败图。[状态边界和缺口](observed-gaps.json)

本次只产生 1 次模型 HTTP 200 和 1 步执行记录。主跨应用任务 `task_1796818712_0c0fcd` 从桌面 CLICK 进入 B 站，另行完成 12 步，属于不同任务。本次冷 OPEN 失败与主任务结果分别保留。[主任务上下文副本](context/primary-click-task-receipt.json)

本目录冻结 24 份来源原始字节，来源、修改时间、大小与 SHA 见 [capture-manifest.json](capture-manifest.json)。其中 16 份 JSON / JSONL 按原字节封装为 [cold-open-evidence-bytes.zip](cold-open-evidence-bytes.zip)，ZIP SHA-256 为 `33c5d81c018be73b478fe0cda87f6c62f97b2295a47899fc8e401cde3eb3b984`。[成员清单](raw-json-members.json) 验证每个解压成员与稳定副本一致，[publication-integrity.json](publication-integrity.json) 核对本阶段其余文件。冻结过程只读取现有文件，原生通知控制专项与十项设备回归的执行结论不在本阶段推定。
