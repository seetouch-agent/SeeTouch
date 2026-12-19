# r11 候选包验证记录

2026-12-09 补充 [#99](/tj-cs10102302-sw/g06/seetouch/-/issues/99)、[#102](/tj-cs10102302-sw/g06/seetouch/-/issues/102)、[#109](/tj-cs10102302-sw/g06/seetouch/-/issues/109) 的实现与验证证据。版本为 `1.8.0-qa.90.99.r11`，versionCode 为 `21`，源码提交为 `a481188505eb3ac10db3cef2f479297ef0348f85`。

APK SHA-256 为 `0dc646863afe1f16e8488c6596520088d9ffe389331912c27231582c4228b4be`，大小 118,207,634 字节。实际核对的 245 项构建输入、APK 内 192 项来源记录与冻结源码全部匹配。

| 文件 | 内容 |
| --- | --- |
| [verification.json](verification.json) | APK 标识、来源核对、JVM 与静态检查回执 |
| [build-status.json](build-status.json) | 构建起止、实际任务及退出状态，省略本机目录 |
| [build-inputs.json](build-inputs.json) | 245 项原始构建输入及 SHA-256 |
| [build-provenance.json](build-provenance.json) | 从 APK 直接读取的 192 项来源记录 |
| [r11-build-inputs.zip](r11-build-inputs.zip) | 245 项原始输入，以仓库相对路径保存 |
| [source-inputs.json](source-inputs.json) | 输入 ZIP 哈希、成员数量、大小和逐项 SHA-256 |
| [source-change-manifest.json](source-change-manifest.json) | 相比 r10 的 12 项变化及问题归属 |
| [source-note.md](source-note.md) | HOME 窗口批准、图标冷启动、笔记 TYPE 的实现说明 |
| [observed-source-tests.json](observed-source-tests.json) | 原源码回归命令结果的观察留存，省略本机路径 |
| [packaged-fixes.json](packaged-fixes.json) | 包内模块及受控回归回执，明确设备和网络使用范围 |
| [native-regression/emulator.json](native-regression/emulator.json) | 同一 APK 在 API 34 上的十项设备受控专项，逐项日志同目录 |
| [approval-replay.jsonl](approval-replay.jsonl) | 六项批准复用回归 |
| [checkpoint-label.json](checkpoint-label.json) | 检查点标签和标识回归 |
| [real-stage/README.md](real-stage/README.md) | API 36 首轮真实任务的停止状态和启动失败证据 |

输入 ZIP SHA-256 为 `bab25a8894cd6dc3dc87af651ac600a6d0453cd022c20e3582140ca8fb4a0b07`，归档校验正常，成员 245 项。源文件原有的实现说明及引用保留。#90 原修复继续归属 Yohan Wei 的 `61e6224320f44f20ddaba5ebf5e5d074baf8b0e7`。

构建、来源、源码回归和受控专项均有成功回执。源码回归 1253 通过、一项跳过、一项警告，JVM 165 总项中一项跳过，零失败和错误。包内受控回归 31 项通过，API 34 设备专项 10 项通过。原源码回归命令没有单独保存标准输出文件，公开材料标注为观察留存，不能写成另一份独立重跑结果。

API 36 首轮真实任务已停止，首步 OPEN 失败，尚未获取完整标题或进入 Notally，未获得新笔记保存成功结论。该首轮与受控结果分开保存，后续真实任务和新候选另附记录。

GitLab 提交接口可能统一文本换行。为保留本目录回执和日志发布前的逐字节校验，另附 [r11-evidence-bytes.zip](r11-evidence-bytes.zip)，包含 24 份 JSON、JSONL 及日志，SHA-256 为 `023341dba576a82350dbc3fe289d11d58c3cf4c06aae10ade7f92433a1ffcd05`。源码原始字节另由输入 ZIP 保留。
