# r11 在 API 34 上的真实对照失败阶段

2026-12-09 冻结任务 `task_1796813582_2d6a51` 的稳定本地证据。指令要求在 B 站搜索“英伟达”，将第一条独立视频的完整标题保存到 Notally 新笔记。APK SHA-256 为 `0dc646863afe1f16e8488c6596520088d9ffe389331912c27231582c4228b4be`，与上级目录 r11 构建及受控回归使用的包一致。

## 已观察过程

任务已进入 Notally 并新建普通笔记。第 7 步模型提出 TYPE，拟写入“一口气了解英伟达，芯片新王凭什么是他？”。执行回执为 `status=ok`、`dispatched=true`，同时 `effect=unchanged`，明确回读输入框为 `''`，未包含目标文本。该派发回执不能作为文字已写入或笔记已保存的证据。

保存的第 7 步完整 UI 显示 `EnterBody` 为可编辑且已聚焦，真实文字为空，hint 为“笔记”。第 8 步模型原始输出只要求点击正文输入框以重获焦点，动作是 CLICK `[500,271]`，没有发送动作。随后任务记录 `unknown_recipient_count`，未见第 8 步执行回执。截图显示普通笔记仍为空，并出现要求核对发送对象数量的人工接管卡。

缓存回执停留在 `RUNNING/current_step=7`，操作日志随后记录 `end_false_more_options` 结束动作。快照分别保留两者各自时点，不把较早缓存状态当作实时运行或终局结论。没有文字写入、新笔记保存或全自动通过的验收证据。

## 分类原因的进一步对照

[分类对照](classifier-replay.json)使用实际 r11 分类器、已观察到的第 7 步完整 UI 和第 8 步 CLICK 摘要，未调用设备或网络。原始输入返回 `bulk_send`，`recipient_count` 为 null。仅把界面描述中的“更多选项”改为“菜单”，其他内容保持相同，结果变为 `{}`。

该对照确定“更多选项”中的“多选”子串足以在这份 UI 和动作输入上触发群发识别，比早先归因于“全选”菜单的假设更具体。早先假设在本轮对照中已修正。分类器文件哈希与 r11 冻结源码和构建输入一致，结果可关联 [#109](/tj-cs10102302-sw/g06/seetouch/-/issues/109)。

第 8 步实际用于分类的整页 UI 尚未独立保存。该对照不能称为完整还原设备第 8 步，也不能解释第 7 步 TYPE 派发后文字仍为空的全部原因。输入未生效与分类误判作为两个现象分别保留。

## 独立单次输入对照

新增 [#110](/tj-cs10102302-sw/g06/seetouch/-/issues/110) 的[独立输入记录](qa-notally-input.json)。它在 `EnterBody` 已聚焦时，通过一次 `selector.set_text` 写入专用标记，返回 `ack=true`。0.39、1.66、4.17 秒三次检查均没有读到该标记，字段仍为 hint 或空值，并保持焦点。离开编辑器后，笔记列表也没有出现该精确标记。

这是与原任务分开的单次输入对照，本次整理仅收录既有结果，没有重新执行输入。该记录未携带 APK 哈希，按独立输入行为证据保存，不据其目录名认定新候选包通过验收。输入确认与回读的差异已有记录，根因仍待定位。

## 文件与来源

| 文件 | 内容和证据类型 |
| --- | --- |
| [task-stage.json](task-stage.json) | 已保存任务回执与操作记录的脱敏阶段快照，包含捕获时点、来源文件时点及哈希 |
| [observed-trace.json](observed-trace.json) | 实际任务查询结果的观察留存，包含第 7 步完整 UI、执行回执和第 8 步原始模型输出，查询输出完整未截断 |
| [classifier-replay.json](classifier-replay.json) | 实际 r11 分类器的受控输入对照，明确未使用设备或网络 |
| [captured-note-page.png](captured-note-page.png) | 本地已保存画面的原始稳定副本，笔记正文为空并显示接管卡 |
| [qa-notally-input.json](qa-notally-input.json) | 单次输入后分时回读及离开编辑器后的列表检查，关联 #110 |
| [capture-index.json](capture-index.json) | 观察留存文件及截图的来源哈希、时点和构建来源核对 |
| [real-api34-json-bytes.zip](real-api34-json-bytes.zip) | 本阶段五份 JSON 的原字节归档，用于核对换行等文本变化 |
| [publication-integrity.json](publication-integrity.json) | 本目录文件实际 SHA-256 和大小 |

`observed-trace.json` 明确属于查询结果的观察留存，原任务没有另行导出对应原始 trace 文件。当前阶段只记录失败、定位证据和未完成项，后续修复及新任务另附验证结果。

JSON 字节 ZIP 由 `capture-index.json`、`classifier-replay.json`、`observed-trace.json`、`qa-notally-input.json`、`task-stage.json` 五份既有文件直接打包，没有新增任务或复测。它不包含 PNG、Markdown 或完整性清单自身。ZIP SHA-256 为 `848b609fef912768d498200736d15c15ce1cd46867ea74d907e14c1fca025852`，逐成员字节已与本地冻结文件核对一致。
