# r18 后补通知专项构建

本目录目前只归档两套已构建的后补测试包，尚未观察到对应执行回执。不能据此宣布通知专项通过。r17 的 b554 测试包三次失败保持独立，不能借用为 r18 结果。

两套测试包都绑定同一个 r18 主 App `7178d2ac4b1792d04af7ba7acf08077a5fd91f7480c0a05528bcb9b6763e78e4`，各自 234 项非 instrumentation 输入与主 App 构建一致。实际本地 App、两套测试 APK 和测试源哈希已逐一核对。

| 后补构建 | 测试 APK SHA256 | 当前证据 |
| --- | --- | --- |
| qa-notification-r18 | 937370de15b6ca4a6c2acf9a25e5ad25823f706cd3ac8736974a9e7724084f29 | 构建成功，未观察执行 |
| qa-notification-drawn-r18 | f577381ec4b152996634f520470896a45948d8f3de8a492b42bfc24945bada85 | 构建成功，未观察执行 |

主 App 构建时的测试源仍为 5db899…，原测试 APK 为 6af542…。两套后补构建都只执行 `:app:assembleDebugAndroidTest`，未重打主 App。

## 测试变化与边界

第一套增加独立 UiAutomation 观察者，读取 SystemUI 系统窗口，允许标题与倒计时合成的文本表达。它在拒绝链执行后仍断言读取到系统标题。第二套在此基础上增加屏幕左侧区域的截图变化和连续帧条件，等待通知栏实际绘制后再保存图。这些都是测试夹具变化，不能从源码和构建成功推断它们已执行或证明先前失败根因。

两套测试仍是固定原生确认流程，未调用 DeepSeek，不覆盖 Runner/Guard 缓存。最终运行结果应以新的原始 instrument 日志、emulator、binding、restoration 和截图另行绑定，不能从旧包继承。

## 入口

[构建与源绑定](package-source-binding.json)、[当前运行证据状态](execution-status.json)、[原件来源](capture-manifest.json)。`build-only/` 保存两套构建日志与输入，`main-app/` 保存主 App 构建参照，`source/` 保留三个不同测试源，两个 diff 明示变化。`raw-json-bytes.zip`、`raw-json-members.json` 和 `publication-integrity.json` 校验此阶段原始字节与文件完整性。
