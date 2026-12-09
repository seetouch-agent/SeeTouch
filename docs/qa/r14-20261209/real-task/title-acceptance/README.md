# r14 标题保存独立验收

标题保存子阶段通过。任务 `task_1796817022_92ab15` 在 API 34 上执行 15 步后完成，14 次模型 HTTP 均为 200，历史与检查点均保存。冷启动后打开已保存笔记，标题栏逐字一致，正文为空。本轮第 8 步仍有旧确认通知误点，已单独记录为 #111，整包验收结论仍受该观察限制。[阶段结论](phase-result.json) · [实际步骤](receipt.json) · [旧通知观察](../heads-up-observation/README.md)

本轮指令要求把搜索“英伟达”后的第一条独立视频完整标题保存到一条新笔记，没有指定笔记字段。实际保存到 `com.omgodse.notally:id/EnterTitle` 的文字为“为什么黄仁勋必须回来？27 分钟讲透这 11 天的博弈！”，共 28 字符，UTF-8 SHA-256 为 `e052278028dcaa2b5f6598a3af43846b3743be5722a96ddc1c8df48e3d245d2a`。正文输入问题 #110 继续保留。[逐字比较回执](note-acceptance.json) · [冷开笔记原图](cold-detail.png)

来源提取首次选到账号横排卡片的 index 58“《无限大》游戏内容介绍”。该原记录保存在 [initial-source-titles.json](initial-source-titles.json)。随后逐项核对第 7 步原图，改选账号卡片下方第一条独立视频的 index 76。更正记录绑定同一任务、第 7 步和原图 SHA，原图 SHA 为 `64eee1410ba58efc262eabd6bbe4ac5e20d8f1a361061854f1653210012c9b13`。前述索引来自 r14 本轮，未沿用 r13 的标题或索引。`raw_equals_trace` 和 `same_pixels` 仅用于绑定观察场景，初选记录的这两个字段不能证明选对了视频。[更正对照](source-selection-correction.json) · [更正后来源](source-titles.json) · [第 7 步原图](step_007.png)

验收前列表数为 4，冷启动后为 5，新增一条。核验结束后该测试笔记已执行“存档”，列表从 5 回到 4。4→5 是验收时的计数。[验收前](note-count-before.json) · [验收后](note-count-after.json) · [冷开回执](cold-note.json) · [存档回执](archive-receipt.json)

逐字比较过程中有两次取证失败，输出为 `missing-window`，退出码均为 1，当次结论为证据不足。已有观察输出完整保留，第一条乱码也保持原样。原始 stdout 未单独保存，准确的单次时间未知，观察记录日期为 2026-12-09。之后成功完成的冷启动逐字比较另有回执，前述取证失败不足以判定笔记保存失败。[失败输出观察记录](r14-observed-missing-window.json) · [证据缺口与边界](observed-gaps.json)

本目录只冻结已有稳定文件。22 份来源文件保持原始字节，来源时间、大小与 SHA 见 [capture-manifest.json](capture-manifest.json)。其中 15 份 JSON / JSONL 已按原字节封装为 [raw-json-bytes.zip](raw-json-bytes.zip)，ZIP SHA-256 为 `f9f02261379ea6c944a14844c7b9d8ad8fc6d8abb2907c5c802bbafdf76dcd08`。[成员清单](raw-json-members.json) 校验每个解压成员与稳定副本一致。[publication-integrity.json](publication-integrity.json) 校验本目录其余交付文件。父级阶段、台账和运行目录未在此子阶段修改。
