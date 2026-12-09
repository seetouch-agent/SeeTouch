# r18 真实跨应用任务：保存了更后视频（#112）

本阶段绑定 `task_1796822553_0f62e1`，App SHA-256 `7178d2ac4b1792d04af7ba7acf08077a5fd91f7480c0a05528bcb9b6763e78e4`。任务流程达到 14 步 COMPLETED、13 次 HTTP 200、历史保存成功，正常 OPEN 确认两次，未记录接管／暂停／批准失效。**内容验收失败：应取先出现的 H3C 独立视频，却跳过它，保存了后面的 NVDA 视频全文。** #112 仍未通过，不能把“落字正确”当成“来源选对”。

实际源帧 [step_007.png](step_007.png) 中账号横排、直播、H3C 卡、后续 NVDA 卡依次出现，SHA-256 `75ea21023abb6cd47573680223112fb5b1116a935efa8b9e67767ba163895b50`。当步真实 CLICK 为 `[500,943]`，落在更后的标题 index103 区域；[step_008.png](step_008.png) 确认进入的是该 NVDA 视频详情。该图标题本身仍截断，完整原文另由原始节点／实际 TYPE 核对，不靠补写省略部分。

首项的判断不只依据两份字符串相等：[source-structure.json](source-structure.json) 显示 H3C 父卡86是结果列表38的独立可点击直属项，拥有 cover87、title88、play_num95、danmakus_num96；购物说明属于 search_sub_card99 附件。按照本轮已冻结的合同，广告样式不自动排除独立视频，附件不改变父视频类型，故其标题 `喷嘴航母H3C，拓竹三代机，多头打印完全体` 在 NVDA index103 之前。[source-titles.json](source-titles.json) 将 index88、bounds 和原 step7 截图逐项绑定；结构树为任务结束后回到保留结果页的回查，不冒充原始整树导出。模型摘要把 H3C 叫“推广”并跳过，不能替代这些卡片结构证据。

实际保存的是 `英伟达连续4天暴跌！黄仁勋还能稳住局面吗？130美元是黄金坑还是价值陷阱？｜NVDA深度分析`，46 字、UTF-8 SHA-256 `ae47600d5363dc7e10fabeff44263e1eefe782732605d26fb6138f550705d55e`。后续源节点103、step11 TYPE、冷开字段回读相符，只证明这个更后条目的文字被留存。计数在验收窗口 5→6，两边各两次稳定采样；[semantic-mismatch.json](semantic-mismatch.json) 明确 failed_wrong_rank，没有正式正确标题的 note-acceptance 通过回执。冷图 [cold-wrong-title.png](cold-wrong-title.png) 有任务完成卡遮挡，不能声称图中无遮挡地读到了全部文字；全文依据字段回读。该完成卡处于结束后阶段，不据此当成接管或旧确认通知复发。

运行元数据还有缺口：回执没有 video_result_observation／source_title_mismatch 事件。已只读核查现有收集器支持这两类事件，但本阶段没有原始 interactions 独立导出，不能断言具体未产出机制，更不能说本轮实际触发了角色标签／防错 guard。它与保存了错误排名这一已观察结果分开记录，详见 [phase-result.json](phase-result.json)。

正常批准及其核验见 [open-operator.jsonl](open-operator.jsonl)；其 finished/RUNNING 表示批准记录程序在两次确认后结束，不是任务最终状态。[operator.jsonl](operator.jsonl) 记录结束后打开新笔记进行冷读。清理状态／时点未独立核实，不从缺少日志推断一定清理或未清理，5→6 也不代表当前数量。正文输入能力未验收，#110 限制保留。独立冷 OPEN 和通知／设备矩阵不并入此阶段，也不写第二完整场景或整包通过。

- [receipt.json](receipt.json)、[semantic-mismatch.json](semantic-mismatch.json)、[phase-result.json](phase-result.json)：实际轨迹与语义失败。
- [initial-capture.json](initial-capture.json)、[capture-manifest.json](capture-manifest.json)、[search-observer-capture-manifest.json](search-observer-capture-manifest.json)、[detail-observer-capture-manifest.json](detail-observer-capture-manifest.json)：不同复制时点与原图／回执来源；不把复制时间当成运行时间。
- [real-task-evidence-bytes.zip](real-task-evidence-bytes.zip)：20 份 JSON／JSONL／任务文字原字节，SHA-256 `00541d3b25c4168d1cb6e028e2715dbd610c554037ee54fcd0fedbe2d6cafd16`；原图保持不变。逐项发布清单见 [publication-integrity.json](publication-integrity.json)，文本接口若统一换行以 ZIP 内字节为准。

后置目标诊断单独补记：[diag-title-detail-intro.png](diag-title-detail-intro.png) 实际显示 H3C 普通视频详情（工匠YiBox、播放／点赞／评论，购买只是关联卡），支持原先按结构作出的 wrong-rank 判定；它发生在任务结束之后，不能归为原任务已点过 H3C，也不是新的完整场景。详情可见标题为 `喷嘴航母！拓竹H3C，三代机！多头打印完全体`，与原列表字段 `喷嘴航母H3C，拓竹三代机，多头打印完全体` 不同，后续全文升级必须绑定同视频身份，不能只要求列表字符串相等。诊断 [diag-list.png](diag-list.png) 的顺序已改变，不能拿该后置列表重建原 step7 首项；原排名仍只由原帧和其绑定结构确定。独立来源／时点见 [post-diagnostic-capture-manifest.json](post-diagnostic-capture-manifest.json)，解释边界见 [post-task-primary-action-diagnostic.json](post-task-primary-action-diagnostic.json)；独立原始点按序列日志没有包含在本阶段。

后置点击汇总补入 [title-destination-proof.json](title-destination-proof.json)：另行搜索后只点标题进入 UnitedBizDetailsActivity，记录工匠YiBox与详情原文、列表／详情字节不同。它是后置独立检查的结构化汇总，不是原任务的动作，也不是完整点按流水。该原件还汇总原任务117条原交互中的新产品事件仍为空；本阶段没有复制全部原交互，仅按汇总属性保留此证据。
