# r18 原生树与分类元数据诊断

这是一次已实际执行的同窗口可逆对照，1 项 instrument 测试通过，耗时 1.856 秒。它证明当前页面的原生树过滤会影响分类元数据输出，不能把它写成真实跨应用任务已通过。此前 14 步任务保存了错误排名，失败结论保持独立。

实际执行绑定主 App `7178d2ac4b1792d04af7ba7acf08077a5fd91f7480c0a05528bcb9b6763e78e4`、后补测试 APK `3b9a3c8a8d5a3c09399b763f660dac0f4af5f8078fb36a60581f52666e6a5c87`，构建目录是 qa-bili-tree-v2-r18，测试源为 4f050a14…。另一个 qa-bili-tree-r18 构建是 37024cc6…、8803 字节测试源 7af6cce6…，保留在 earlier-diagnostic 下作溯源区分，不当作本次执行包。实际二进制、两个不同测试源及各自输入均已核对，不能只按相似目录名绑定。后补只构建测试 APK，未重打主 App。

| 阶段 | flags | 窗口 | 原生树节点 | 输出行 | 字段数及角色 |
| --- | ---: | ---: | ---: | ---: | --- |
| original | 81 | 1126 | 85 | 53 | 53 条 9 字段，无角色 |
| without_nonimportant | 81 | 1126 | 85 | 53 | 53 条 9 字段，无角色 |
| with_nonimportant | 83 | 1126 | 158 | 53 | 50 条 9 字段、3 条 12 字段，全部为 video |
| restored | 81 | 1126 | 85 | 53 | 53 条 9 字段，无角色 |

生产 Service 和 DeviceBridge 的输出统计逐阶段一致。原始、显式关闭该位和恢复后三份完整阶段载荷相等。开启差值为 2 的 FLAG_INCLUDE_NOT_IMPORTANT_VIEWS 后，树中出现原来被折叠的 result_container、cover、video_layout 等结构，编码器输出了三个 video 标签；指定 H3C 标题也从未标记变为标记。恢复后标签归零。本轮没有测到 nested 或 live，不能称三类卡片全通过。 此对照不指定修复必须永久开启该标志；兼容默认精简树也是可独立验证的修复方式，本阶段不替尚未完成的候选 APK 背书。

## 实际验证与边界

[原 instrument 日志](original/instrument.txt) 的四段 JSON 与 [原结果回执](original/result.json) 中四个阶段逐项相等。same_window_after 均为 true，窗口均为 1126。这是后续独立诊断页面上的配置对照，不是原 14 步任务每一帧的重放。

本轮直接调用安装中生产 Service.uiNodes 和 DeviceBridge.uiNodes，并检查原生树及活动窗口。它没有实测 Python 解析、controller 序列化、VideoResults、Runner 注入/标题防错或 Notally 保存链。

原件保留了真实返回行的数量、字段宽度、角色统计及固定资源结构 edges，没有保存全部 53 条制表符原行全文，也不是完整未过滤的 AccessibilityNodeInfo 转储。因此不能从统计补造逐行标题、首项标志或节点元数据。

## 还原证据

测试源码通过 finally 恢复原 flags，并再次测得 flags=81，结构和输出回到原始状态。instrument 原日志明确记录 flags_restored=true。外层原结果记录 accessibility_settings_restored=true，本阶段没有独立的设置前后值原文，不能补出更细恢复状态。所有操作均已由原执行者完成，本次归档没有操作设备或再次切换标志。

## 文件入口

[阶段对照](phase-comparison.json)、[包与源码绑定](package-source-binding.json)、[验证范围](verification-boundaries.json)、[来源与捕获时间](capture-manifest.json)。original 保留两份执行原件，build 保留实际诊断、先前诊断与主 App 构建参照，source 保留实际与先前测试源、生产编码器/桥接/配置。`diagnostic-source.diff` 对比两套测试源。`raw-json-bytes.zip` 保存原 JSON 字节，`raw-json-members.json` 和 `publication-integrity.json` 校验全部归档，原日志换行与字节保持不变。
