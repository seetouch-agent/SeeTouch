# r16 原生通知控制专项首次失败

**本次专项实际执行 1 项、失败 1 项，尚未通过。** Android instrumentation 报告耗时 18.233 秒，失败位于 `NativePendingConfirmationInstrumentedTest.kt:210`，提示 `no distinct second confirmation after first screenshot and gesture`。原始 instrument 日志与 JSON 已先冻结到独立观察目录，本阶段复制其稳定字节。[原始日志](1-approvalDoesNotCoverNextFrameAndShadeActionsStayBoundToTheirRequest.txt) · [执行结果](emulator.json) · [阶段结论](phase-result.json)

本次绑定 App SHA-256 `91bbb1c7945da5747e6c93b2f9dc8aef09b54f1bc7ec52a237eaf212ab48c70e`、测试 APK `6af542e5abd833c10e7d0725b0580d7780f2523ecc146b8e1f70b03e737a7a8c` 和 NativePending 源码 `5db899384c3c65444ec71b7ef0ba577d3232118d9dac423acab74fcc8af02cff`。本地两个 APK 的实际字节与构建核验记录一致，保存的测试源码、计数夹具和 TaskController 均与该次构建输入哈希一致。这里记录 r16 的实际执行，未沿用 r15 执行结论。[绑定核对](package-source-binding.json) · [构建核验原件](build/verification.json)

第 210 行等待条件同时要求“当前 pending id 与首次不同”和“夹具点击数等于 1”。单一超时日志无法区分哪项条件没有成立，也没有导出超时时的 id、点击数、worker 状态或异常。运行已经到达首次实际 pending、可见批准按钮及真实通知动作等前置检查，随后在 shell 点击批准按钮后超时。失败位置之后的帧差异阈值检查、旧通知 allow/stop 重放、当前通知栏拒绝和最终点击数检查均未执行到，不能据此宣布 #111 的完整原生验收通过。[实际测试源码](source/NativePendingConfirmationInstrumentedTest.kt)

本测试在第 101—160 行以 `native_confirm_probe` 替换整个任务入口，分别在第 128、138 行顺序调用生产确认回调，没有经过 Runner／Guard 的批准复用匹配。第 210 行的失败因此不能直接证明“旧批准覆盖了新操作”。可能停在首个批准点击、批准后的原生截图或手势、第二次回调、夹具计数读取或服务状态等环节，当前证据不足以选择其一。[生产确认 owner 源码](source/TaskController.kt) · [诊断边界](diagnosis-boundary.json)

预检记录显示服务最终达到 `bound=true / crashed=false`，随后按测试设计把下一次绑定交给夹具。专项结束时 `restored=true`，最终 unbound / unconfigured 对应原先关闭的配置，不能单凭最终未绑定判为准备失败。[绑定过程](binding.json) · [恢复回执](restoration.json)

12 份来源保持原始字节，来源、修改时间、大小与 SHA 见 [capture-manifest.json](capture-manifest.json)。其中 6 份 JSON 已按原字节封装为 [notification-failure-json-bytes.zip](notification-failure-json-bytes.zip)，ZIP SHA-256 为 `107c6da1aa6b9f65f77b9955e92111618b84646cf6daa580f8c75fb4eea22369`。instrument 日志另按原字节保留。[成员清单](raw-json-members.json) 和 [publication-integrity.json](publication-integrity.json) 核对本阶段全部交付字节。冻结与诊断只读取已有文件，未操作设备或重新执行专项。
