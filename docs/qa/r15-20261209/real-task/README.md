# r15 真实任务阶段

**首次打开 B 站后仍发生 unknown 人工接管，本轮需要人工继续，整包尚未通过。** 2026-12-09T12:07:37Z 记录检查 B 站并继续后，任务完成 11 步，11 次模型 HTTP 均为 200，历史与检查点均保存。随后冷启动逐字核对通过，完整标题保存到一条新笔记的标题栏，正文为空。[阶段结论](phase-result.json) · [实际回执](receipt.json) · [人工恢复记录](operator.jsonl)

任务为 `task_1796817906_71d760`，环境 API 34，r15 APK SHA-256 为 `776d2977417cd3bffd4caa13e34247ae3084e4d46950e2ba9f4bba48ca127ada`。原指令要求把搜索“英伟达”后的第一条独立视频完整标题保存到 Notally 新笔记，没有指定笔记字段。[任务原文](task.json)

1. 第 1 步 HOME OPEN 的窗口与组件核验均匹配，记录 `open_dispatch_accepted` 和 `execution_success=true`。之后进入 unknown 接管，界面稳定等待被中断，效果回读停止。接管原始卡图未稳定保存，具体 unknown 原因尚不能由通用提示判定。
2. 人工恢复后，第 2—5 步完成搜索。第 6 步批准打开 Notally，第 7 步实际入模图为干净的笔记列表页，没有旧确认通知横幅，模型正确选择“记笔记”。该原图 SHA-256 为 `a449c89a8b69ad87cc37a204597fff0360d556d7a08620488b1798e2dd797a7c`，与独立观察冻结副本一致。这是 #111 在本次跳转中的正证据，适用范围限于该入模帧。[实际入模原图](step_007.png) · [跳转与帧绑定](after-open-notally.json) · [独立冻结清单](notally-first-model-frame/capture-manifest.json)
3. 第 8 步选空标题栏，第 9 步输入完整标题且效果回读 verified，第 10 步返回列表保存，第 11 步核对新增笔记后 COMPLETE。完整标题为“一口气了解英伟达，芯片新王凭什么是他？”，共 19 字符，UTF-8 SHA-256 为 `874ea7c22987427d582726c182b40c819dd61eb13b51349ce5c44ea74cbff21c`。本轮来源为第 6 步原图中的 index 76，来源和冷开比较均绑定本次任务与 APK。[来源回查](source-titles.json) · [第 6 步原图](step_006.png) · [逐字比较回执](note-acceptance.json)

验收前列表为 4 条，冷启动后为 5 条，新增一条。核验后执行“存档”，列表从 5 回到 4，发生时间见原始存档回执。4→5 表示验收时的计数。[验收前](note-count-before.json) · [验收后](note-count-after.json) · [冷开回执](cold-note.json) · [存档回执](archive-receipt.json)

[cold-detail.png](cold-detail.png) 有“任务完成”浮卡遮住部分标题，完整文字的一致性依据逐字比较回执。独立观察另存的 [screen.png](observer-after-notally-open/screen.png) 是后来的 Notally 进度画面，不能替代最初 B 站接管现场，也不作为模型输入图。原始接管图缺口、#110 正文输入边界与本次观察范围见 [observed-gaps.json](observed-gaps.json)。

本阶段没有以真实任务结果替代原生专项回归。重建测试 APK `6af542e5abd833c10e7d0725b0580d7780f2523ecc146b8e1f70b03e737a7a8c` 的执行通过结论仍须独立回执，冻结时的构建状态记录明确没有纳入执行回执。[冻结时回归状态](context/regression-status-at-freeze.json)

31 份来源文件均保持原始字节，来源、修改时间、大小与 SHA 见 [capture-manifest.json](capture-manifest.json)。23 份 JSON / JSONL 已封装为 [real-task-evidence-bytes.zip](real-task-evidence-bytes.zip)，ZIP SHA-256 为 `898af407c5dba5e694753d4815425f9e9165a0642cb4080ad73e4a72124777d7`。[成员清单](raw-json-members.json) 核对解压字节与稳定副本一致，[publication-integrity.json](publication-integrity.json) 核对本阶段其余文件。父级材料、台账和运行目录在冻结过程中只读。
