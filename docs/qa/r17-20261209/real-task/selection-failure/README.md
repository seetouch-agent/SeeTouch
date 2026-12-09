# r17 真实跨应用任务：账号卡标题误选（#112）

本阶段绑定 `task_1796821124_4360bf`，App SHA-256 `d9bc923610b500ef9fccdbec5c0a6a14f9cc37ef4dcbd690e18de36acdbb8732`。任务要求搜索“英伟达”并保存第一条独立视频的完整标题，但第 7 步实际选中了账号卡横排内的 `《无限大》游戏内容介绍`。**任务流程到 COMPLETED，内容验收失败。** 该发现独立关联 [#112](https://git.tongji.edu.cn/tj-cs10102302-sw/g06/seetouch/-/issues/112)，不与 #108 字面保留混为同一问题。

[step_007.png](step_007.png) 是本轮第 7 步的真实模型输入，SHA-256 `31c7b433e53888f811993ed9d4199efe6690f58db33f53da8fa8971497fa4999`，已目视核对：`《无限大》游戏内容介绍` 明确位于英伟达GeForce账号卡中的横向三视频区域。与其相反，[receipt.json](receipt.json) 当步摘要宣称“顶部是官方账号卡片，已跳过”，随后把该横排标题当成独立结果并 OPEN Notally。本结论依据本次原图，不套用 r14 旧画面。下方有直播、H3C 推广及后续条目，当前没有把某个下方标题硬指定为正确答案；完整第 7 步原始 UI 树未收录，不把模型摘要当作原始节点。

原回执实际为 13 步 COMPLETED、12 次 HTTP 200、历史保存成功，而不是整体通过：搜索／跨应用／新建笔记的流程完成了，却保存了错误来源的文字。启动前记录 `cold_before=true`，本阶段没有独立进程列表原件；首步为 OPEN。两次正常批准分别为 B 站和 Notally，事件里没有接管、暂停或批准失效。[after-open-bili.json](after-open-bili.json)、[after-open-notally.json](after-open-notally.json) 及各自原帧记录实际切换结果。独立冷 OPEN 补测另见 [cold-open](../../cold-open/)，不把它当成第二完整场景。

验收窗口列表计数 4→5，冷开记录及 [cold-wrong-title.png](cold-wrong-title.png) 显示错误标题仍在笔记中、正文显示空内容提示。它只能支持“错误文字确实写入并留存”，不能成为正确独立视频内容的验收。没有正式正确预期标题的 exact-equal 通过回执。[source-titles.json](source-titles.json) 原提取器返回 H3C 推广候选，[semantic-mismatch.json](semantic-mismatch.json) 原判定将该候选标作 expected_video；两份原记录照实保留。像素／节点匹配不等于结果类别或答案选择正确，本阶段只确认账号卡标题选错，不将该候选升级成标准答案。[bili-result-structure.json](bili-result-structure.json) 是完成后重开同一保留结果 Activity 的部分 parent_index／row_roots 回查，报告所选标题 bounds 未变；它提供结构佐证，不能冒充完整的原第 7 步 UI 树。

[operator.jsonl](operator.jsonl) 为初次冻结的前序操作记录；[operator-after-task.jsonl](operator-after-task.jsonl) 另保留任务后的完成卡关闭记录；正常跨应用确认见 [open-operator.jsonl](open-operator.jsonl)。[notes-after-cold.png](notes-after-cold.png) 中的“任务完成”浮层处于结束后阶段，不当作旧确认通知或接管复发。清理状态／时点未独立核实，4→5 是验收窗口历史计数，不据此断言当前数。

- [phase-result.json](phase-result.json)：实际结果、错误类别、源内容及验收边界。
- [initial-capture.json](initial-capture.json)、[capture-manifest.json](capture-manifest.json)、[observer-capture-manifest.json](observer-capture-manifest.json)：独立复制时点、来源和原字节哈希。读取原件后已把初始暂定阶段标签纠正为原件本身的 13 步 COMPLETED；不改变实际任务结果。
- [selection-failure-evidence-bytes.zip](selection-failure-evidence-bytes.zip)：19 份 JSON、JSONL 和任务文字原字节，SHA-256 `011b6f6ce1f340b433e1c1dec3adb2babb00a3aea927f437c01c0957ffce50ed`。PNG 保持原件，不编辑；完整发布清单见 [publication-integrity.json](publication-integrity.json)。文本接口若统一换行，以 ZIP 内字节为准。

该有限阶段不作完整场景通过、整包通过、通知／设备矩阵通过或 #110 正文能力通过结论。上层主 dossier 与冷 OPEN 补测均独立保留。
