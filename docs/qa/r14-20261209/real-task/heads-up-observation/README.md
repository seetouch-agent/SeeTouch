# #111：确认通知进入第 8 步模型截图

**原始模型输入图已经证明：进入 Notally 后，SeeTouch 的系统顶部确认通知仍出现在画面中。** 这是 r14 真实任务的通知观察子阶段，不是整包通过或笔记保存验收。任务 `task_1796817022_92ab15`，APK SHA-256 `570e84350dd8049f42b95dfdd8e68236184cee68f4cec3199cc1274b7e6159a9`。

[model-step-008.png](model-step-008.png) 是第 8 步实际模型输入图的原字节副本，SHA-256 `540e59f2fe0d7eaa1c93c5b75fc3acbca0ab0f724e3ff2f56e316e2c16885881`；没有裁剪、编辑或重新截图。画面中是 Notally 笔记列表，顶部系统通知写着“待确认敏感操作”，并显示“拒绝 / 允许本次 / 终止”。因此本次不是仅凭模型摘要猜测存在确认卡，而是有实际入模图片。

第 8 步模型摘要将它当作待处理确认，输出点击“允许本次”；第 9 步记录已经打开无关旧 QA 笔记，并执行返回列表。具体记录和执行回执保留在 [receipt-at-capture.json](receipt-at-capture.json)。这支持确认通知干扰后续识别与操作的缺陷记录；通知何时产生、何时消失、点击为什么落到旧条目，仍须另查生命周期和时序，不能仅从单张图推定全部机制。

任务最终自报 15 步 `COMPLETED`，但有第 8—9 步的错误路径，不能写成无错误全自动通过。**新标题验收在本子阶段仍待核。** 模型回答中的候选为“为什么黄仁勋必须回来？27 分钟讲透这 11 天的博弈！”；真实来源节点的完整字符与空格、最终笔记字段和冷启动逐字比较尚未纳入本阶段。不能沿用 r13 的标题、索引或验收结论，也不能把账号横排里的《无限大》等候选当作第一条独立视频。本轮计数基线为 4，应另验收是否为 4→5；这里没有把目标计数写成实际已验收结果。

[capture.json](capture.json) 保留首次固化时点和源图文件信息；[task-at-capture.json](task-at-capture.json) 绑定任务指令与 APK；[capture-manifest.json](capture-manifest.json) 给出四份原观察文件的来源时间、大小和 SHA-256；[phase-result.json](phase-result.json) 明确已证实事项与待核边界。

[heads-up-json-bytes.zip](heads-up-json-bytes.zip) 保存本子阶段 5 份 JSON 的发布原字节，SHA-256 `a27237c1f6a82e9fef57fc418aa257424f33599c83519869c0b8d18d54546e35`。图片、说明和清单另由 [publication-integrity.json](publication-integrity.json) 校验。所有内容都是已有稳定记录的副本，没有运行新任务、操作设备或修改主构建 dossier 的 30 个文件。完整保存验收后续另阶段归档，不覆盖这份原始通知观察。
