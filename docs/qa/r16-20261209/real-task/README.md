# r16 真实主任务：CLICK 启动，标题保存验收

本次任务完成 **12 步、12 次 HTTP 200，历史保存成功**，已保存记录中没有接管、暂停或批准失效。正常跨应用确认仅有一次，目标为 Notally；无需额外人工恢复。**首步是点击 B 站图标，不是显式 OPEN 冷启动补测，不能拿这次完成替代 OPEN 覆盖或整包通过。** 任务 `task_1796818712_0c0fcd`，App SHA-256 `91bbb1c7945da5747e6c93b2f9dc8aef09b54f1bc7ec52a237eaf212ab48c70e`，环境 API 34。

指令：“打开哔哩哔哩，搜索‘英伟达’，然后把搜索结果里第一条独立视频的完整标题保存到 Notally 的一条新笔记里。” 本轮从来源 index 101 / 第 6 步核对完整标题，标题栏保存并退出，再打开详情检查。第 7 步是批准切入 Notally 后的第一个实际模型输入图：[step_007.png](step_007.png)；画面没有旧确认横幅，模型直接点击新建按钮。此图与 [after-open-notally.json](after-open-notally.json) 的帧哈希相符，只证明这张图的状态，不外推所有帧或所有设备。

本轮验收的标题为 **为什么黄仁勋必须回来？27 分钟讲透这 11 天的博弈！**，共 **28 字符，空格原样保留**，UTF-8 SHA-256 `e052278028dcaa2b5f6598a3af43846b3743be5722a96ddc1c8df48e3d245d2a`。源图 [step_006.png](step_006.png) 中，前面的官方账号横排推荐、直播和广告均不算独立视频，所选来源为“喵工智能KONG”的独立视频。没有复用旧任务的标题或索引。

原 trace 的来源标题行有截断，原节点 bounds 未完整保留；这两个限制没有隐藏。[source-titles.json](source-titles.json) 记录后续完整来源节点回查、原图标题区域坐标与 RGB 像素哈希；现有 [bili-title-recheck.png](bili-title-recheck.png) 与原第 6 步对应区域逐像素一致，本次归档再次只读核实了这一点，没有重新绘图。原 trace、后续节点、模型摘要分别保留，未把模型写出的全文代替来源证据。

独立验收回执 [note-acceptance.json](note-acceptance.json) 为 `cold_launch=true`、`exact_equal=true`，字段 `EnterTitle`，正文为空。列表历史计数 **4→5**，见前后计数 JSON 及 [before-notes.png](before-notes.png)、[cold-list.png](cold-list.png)；冷启动后详情见 [cold-detail.png](cold-detail.png)。任务完成、图片提取、后续来源复查和冷启动验收的时间分别保留，不把文件提取时间当任务执行时间。

任务期间的按钮回执见 [open-operator.jsonl](open-operator.jsonl)：只确认了 Notally 的合法跨应用请求，没有人工接管恢复按钮记录。清理状态和时点未独立核实，见 [cleanup-observation.json](cleanup-observation.json)；缺少 operator.jsonl 不能证明未执行清理，当前也不能写成已清理。4→5 只属于验收窗口的历史计数，不据此断言当前列表数量，也不编造清理日期。

两张原始模型帧及当时任务/回执由观察快照固化，原清单保留为 [model-frame-capture-manifest.json](model-frame-capture-manifest.json)。本次稳定副本的来源、大小、修改时点和 SHA 见 [capture-manifest.json](capture-manifest.json)，结果边界见 [phase-result.json](phase-result.json)。

另一个明确 OPEN 冷补测、通知专项以及其他设备/十设备范围均在独立阶段，本目录不合并计数。#110 正文仍不支持。本轮标题目标验收通过，只代表这个主任务实例和上述条件，不是整个 APK 所有问题已解决。

[real-task-evidence-bytes.zip](real-task-evidence-bytes.zip) 保存本阶段 13 份 JSON / JSONL 原字节，SHA-256 `23ecae451f8df0b29b1ba3bb34cc1076a068bbce04f30d821c7c9a61bddfafab`。六张已有图片直接复制，未修改；[publication-integrity.json](publication-integrity.json) 给出完整发布清单。没有运行新任务、操作设备或修改父目录主构建的 23 份材料。
