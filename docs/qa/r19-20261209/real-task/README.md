# r19 设备真实任务：普通路线有限通过

`task_1796824972_89c348` 在 App SHA-256 `50c8a9c69dd3982147ca92aa9bebae26764e5161c07866d0913815b705b8e6c1` 上完成14步、13次HTTP200，历史保存成功。实际首项角色／点按／详情／TYPE／冷开新增笔记证据闭合，**仅该普通路线通过**。[#113](https://git.tongji.edu.cn/tj-cs10102302-sw/g06/seetouch/-/issues/113) 的离线中途换视频反例仍然失败，见 [独立反例](../identity-counterexample/)；整包继续不可交付，不用本次顺利来覆盖它。

源画面是本轮 [step_007.png](step_007.png)，首条NVDA独立视频在账号横排之前，不能套用r18的旧排列。独立Native数据在任务运行中取得，source index41属于列表直属可点击card39，含cover40与title41；运行时 video_result_observation 同时识别该首项和三个nested账号内嵌标题。ranked_video_target 将模型提议 `[500,285]` 调为标题中心 `[719,204]`，实际派发并进入详情，随后出现 ranked_video_open／ranked_video_detail。本路线两步之间没有另选视频。源卡／坐标／原帧绑定见 [source-titles.json](source-titles.json)、[source-structure.json](source-structure.json)、[video-detail-path.json](video-detail-path.json)，事件见 [receipt.json](receipt.json)。

原文为 `英伟达连续4天暴跌！黄仁勋还能稳住局面吗？130美元是黄金坑还是价值陷阱？｜NVDA深度分析`，46字、UTF-8 SHA-256 `ae47600d5363dc7e10fabeff44263e1eefe782732605d26fb6138f550705d55e`。列表完整节点、详情Native字段、runtime详情事件、step11实际TYPE和最终冷开原生EnterTitle逐字相同；全角竖线等标点未归一化。step8与native详情图的标题仍因布局截断，不能说从这些像素补读出了全文；完整文字依据原生字段／可访问标题元数据。最终 [verified-new-note.png](verified-new-note.png) 已目视核对全文无遮挡、正文空提示，回执为 cold_launch／exact_equal／body_empty 真。

已有同名旧笔记，故不只按标题相等验收：

| 阶段 | 原证据 | 同名条目 |
| --- | --- | --- |
| step9新建前 | 原模型输入与原UI节点 | 旧一条，“40 分钟 前” |
| step11写入、step12保存 | 实际TYPE verified与返回动作 | 新建一条，未覆盖旧笔记 |
| step13保存后、step14重开 | 原帧／原UI时间线与点击位置 | 上方“片刻之前”，下方旧“40 分钟 前”；实际重开上方新条 |
| 初次冷开后 | cold-matching-cards | “2 分钟 前”／“42 分钟 前” |
| 最终冷开核验 | new-same-title-note | “10 分钟 前”／“50 分钟 前” |

6→7由原生collection位置0–6两次稳定覆盖确认，并返回列表顶部；同名时间线、唯一新建按钮、实际写入、上方新条重开和冷读共同排除误验旧记录。见 [duplicate-timeline-raw.json](duplicate-timeline-raw.json)、[new-same-title-note.json](new-same-title-note.json)、[note-count-before.json](note-count-before.json)、[note-count-after.json](note-count-after.json)、[note-acceptance.json](note-acceptance.json)。初次cold记录 `cold-note-before-scroll-proof.json` 与后次 `cold-note.json` 都保留，不覆盖成同一次检查。没有读取或复制数据库。

首OPEN执行字段 latency为7344ms、effect=verified；它不是安全扫描耗时、恢复时间或全程耗时。正常批准仅step1进B站、step8进Notally各一次，事件无takeover／pause／confirmation_invalidated。另有一次测试环境恢复接续，open-operator的resumed时点为 `2026-12-09T14:03:43.073381+00:00`；旧六条保留有计数与step9原图支持，但独立恢复命令回执未收录，因此不称全程无人干预，也不把它写成产品接管。批准程序的finished/RUNNING只是两次确认后停止记录，任务最终状态由COMPLETED回执确定。

首Notally模型输入 [step_009.png](step_009.png) 干净，无旧确认heads-up，是#111一次真实正例，不代表完整通知专项通过。结束后的“任务完成”卡与旧确认通知分开看。清理状态／时点未独立核实，6→7是验收窗口历史计数，不能据此断言当前数量；#110正文能力也未因此获得支持。

- [phase-result.json](phase-result.json)：本次有限通过、人工接续与已知#113失败边界。
- [initial-capture.json](initial-capture.json)、[capture-manifest.json](capture-manifest.json) 和两份observer manifest：原件来源、独立复制时点和哈希，不把复制时点当运行时间。
- [real-task-evidence-bytes.zip](real-task-evidence-bytes.zip)：23份JSON／JSONL／任务文字原字节，SHA-256 `8dafd55976f4339fdd0bc63e3b22dd1793e3221701be875266338db5eb885b75`；原PNG不编辑。完整发布清单见 [publication-integrity.json](publication-integrity.json)，文本接口若统一换行，以ZIP字节为准。
