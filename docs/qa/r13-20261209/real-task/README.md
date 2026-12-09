# r13 真实任务：人工恢复后完成标题保存

**第 2 步仍发生普通首页 unknown 接管，需要检查画面并通过“继续”恢复；本轮不能记为全自动通过或整包验收通过。** 恢复后任务完成 13 步，14 次模型 HTTP 均为 200，历史保存成功。随后独立验收确认：第一条独立视频的完整标题保存到一条新笔记的标题栏，冷启动后逐字一致；正文仍为空。r13 APK 为 `b57ea17c5cd1946fe425b1bafb531820f6339cf7ea25323d24a0c639d3ed425d`，任务为 `task_1796815998_fd49a9`，环境 API 34。

指令为：“打开哔哩哔哩，搜索‘英伟达’，然后把搜索结果里第一条独立视频的完整标题保存到 Notally 的一条新笔记里。” 目标是保存完整标题到一条新笔记，没有指定必须填正文；本轮走空标题栏路径。#110 正文自动输入限制继续开放。

关键过程见 [receipt.json](receipt.json)、[operator.jsonl](operator.jsonl) 和 [phase-result.json](phase-result.json)：

1. 第 1 步首次 OPEN 已获允许，但 HOME 窗口绑定随后不一致，出现 `home_binding_changed`，记录 `executed=false`。之后模型改为 CLICK；这是初次 OPEN 的取消，不能写成该 OPEN 已执行。模型第 1 步摘要声称看见自家确认卡，但没有该步原图，不能把模型描述当视觉事实。
2. 第 2 步 CLICK 启动 B 站后，回读出现 `post_action_read_blocked=unknown`，进入人工接管。测试当时查看的保存画面为普通 B 站首页；`screen.png` 后来被覆盖，稳定原图未另存，现图没有被用来补造当时画面。11:35:14Z 记录 `checked_normal_home_resume`，随后 trace 的第 3 步出现 `takeover_end` / `running`。这次人工恢复必须计入结果。
3. 第 3—7 步完成搜索。来源回查为第 7 步、节点 index 41；[step_007.png](step_007.png) 与 trace 引用的图片 SHA 一致。第一张可独立播放的单视频卡片标题完整显示，下面的 UP 主集合卡不当作独立视频。
4. 第 7 步批准打开 Notally，第 8 步新建笔记，第 9 步选空标题栏，第 10 步 TYPE 原文并回读核实。第 11 步 BACK 未退出编辑，第 12 步改点应用左上角返回；第 13 步在列表核对后 COMPLETE。
5. 完成后另做验收：Notally 冷启动、打开已存条目，标题逐字一致，正文为空。验收窗口内列表数从 3 增到 4。11:39:25Z 又执行 `archive_verified_r13_fixture`，归档已核验的测试笔记；3→4 是验收时的历史计数，不表示当前列表仍为 4 条。

保存的标题为 **一口气了解英伟达，芯片新王凭什么是他？**，共 19 个字符，UTF-8 SHA-256 为 `874ea7c22987427d582726c182b40c819dd61eb13b51349ce5c44ea74cbff21c`。[source-titles.json](source-titles.json) 记录来源节点及同像素回查；[note-acceptance.json](note-acceptance.json) 记录 `cold_launch=true`、`exact_equal=true`、标题字段与空正文。[cold-detail-uncovered.png](cold-detail-uncovered.png) 为去掉遮挡后的已保存笔记画面；[before-notes.png](before-notes.png) 和 [cold-list.png](cold-list.png) 对应验收前后的列表状态。图片均直接复制，没有修改。

测试读取脚本还出现过 `JSONDecodeError` 并退出，原始 stdout 未另存。它属于单独的测试脚本错误观察，不能据此断言 APK 保存失败、模型服务失败或具体根因。原图和错误输出的缺口、证据类型及边界集中见 [observed-gaps.json](observed-gaps.json)。HTTP 成功、任务自报 COMPLETE 与保存验收是不同证据；本轮保存结论依据来源回查和冷启动逐字核对，仍带有前述人工恢复条件。

[capture-manifest.json](capture-manifest.json) 给出本次稳定副本的来源文件名、原修改时间、字节数和 SHA-256。[real-task-evidence-bytes.zip](real-task-evidence-bytes.zip) 保存本阶段 12 份 JSON / JSONL 的原始发布字节，SHA-256 `6bc449cfffea7e381db73826894cac671797b750112b79acca5151113e862984`；这只是现有材料的归档，没有重新运行任务。图片和说明由 [publication-integrity.json](publication-integrity.json) 单独校验。父目录的 29 份主构建材料未修改。
