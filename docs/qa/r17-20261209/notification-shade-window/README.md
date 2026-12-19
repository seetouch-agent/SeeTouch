# r17 第三轮原生通知失败现场

本阶段独立归档 `notification-shade-window` 的实际失败与两张观察图。归档已完成，测试没有通过，根因仍未知。前两轮的归档保持原样，本目录的图不能代表它们的现场。

App 仍为 `d9bc923610b500ef9fccdbec5c0a6a14f9cc37ef4dcbd690e18de36acdbb8732`，测试 APK 为 `b554efe5b4450a464445a60beb787e903cc4e1a70ae1a86b87e16989d50e35cb`，对应后补诊断测试源 `d296fff0d9001ea20c8e01f8daaaa9d7fe329fe9c043169d2882ef8e99a6ff27`。主 App 构建时的测试源为 5db899…，此处没有把后补测试当成重打主 App。

## 图里实际是什么

已实际打开两张原图核对。虽然文件名叫 fixture-frame，它们确实显示展开的系统快捷设置和通知栏，前景仍是 SeeTouch 等待确认浮窗。底部还能看见静音区的确认通知，部分通知文字被浮窗遮挡或与倒计时合并展示。它们不是单纯的夹具页面图。

[第一张原图](original/fixture-frame-0.png) 和 [第二张原图](original/fixture-frame-1.png) 对应 [两条观察记录](original/focused.jsonl)，时间约为 2026-12-09 13:11:08Z 与 13:11:14Z。两条记录都显示 resumed Activity 是测试夹具，当前焦点为 `SeeTouch progress`。这意味着底层 Activity 仍是夹具，同时系统通知栏与审批浮窗可共同出现在屏幕上。

这两张图是独立观察截图，不是测试里计算 0.0 变化比例时的“批准后首个生产截图”。记录没有逐图导出 pending id，不能靠文件名补出精确执行阶段。

## 失败与范围

[原始回执](original/emulator.json) 和 [instrument 日志](original/1-approvalDoesNotCoverNextFrameAndShadeActionsStayBoundToTheirRequest.txt) 均记录实际失败，断言仍在诊断源第 255 行。失败前，独立第二确认、夹具点击计数为 1、测量裁剪区变化为 0.0、新通知操作发布，以及旧允许/终止不能改变第二确认等检查已经执行。当前通知拒绝和最终结束链没有执行到。失败时 `second_requested`、pending=2、worker active，RUNNING。日志 clicks=-1 是读不到夹具计数时的回退值。

测试读取条件同时要求 SystemUI 所属根、节点可见、标题文本完全相等。生产审批浮窗在有确认时可聚焦，两条焦点记录和图提供了真实线索。但是没有当时的 SystemUI 节点树，无法区分精确标题匹配、通知分组展示、浮窗遮挡或可访问窗口暴露等因素，不能只凭焦点宣布根因。新通知此前已断言发布，图上也存在确认通知，不能写成“通知未发布”。

这是固定原生夹具流程，没有发起 DeepSeek 调用，也未验证 Runner/Guard 审批缓存。后续恢复回执 restored=true。

## 原件与核验

[图像观察](frame-observations.json) 与 [结果边界](result-and-boundaries.json) 解释每项证据的用途。`original/` 保留本轮七份原件的完整字节，源修改时间和留存时间见 [来源清单](capture-manifest.json)。`source/` 和 `build/` 独立绑定诊断源、浮窗/通知服务与 App、测试 APK。`raw-json-bytes.zip` 保留捕获 JSON/JSONL 原字节，`raw-json-members.json` 与 `publication-integrity.json` 校验归档完整性。

## 通知标题合同复核

[标题对照](notification-title-contract.json) 确认：诊断测试第 180 行期待的是通用标题“SeeTouch · 待确认敏感操作”，生产 NotificationContent 第 13 行恰好生成同一标题，Service 第 189 行直接 setContentTitle。测试并没有把“发送消息确认测试”误当通知标题。倒计时由 Service 第 202–203 行另设 subText。系统画面把标题与倒计时一起展示，是否也合成同一个无障碍 text 节点仍需节点树，现有证据不能把精确匹配失败归为标题写错或产品通知缺失。
