# APK 构建与发布候选

`version.properties` 是 Android versionName/versionCode 的唯一入口，界面读取 BuildConfig。
本分支为 **1.6.0-rc.1 / 8**。公共 **1.4 稳定发布线**与开发 **1.5.1**、当前 RC 源码可以分开推进；Issue #29 的关闭理由是有意保留这种发布节奏。版本不同本身不表示公共稳定包失效，也不能据此宣称稳定包包含当前开发功能。

验证应绑定**同一 tag 的源码、候选 APK、`manifest.json` 和 `SHA256SUMS.txt`**。例如，1.4 稳定包应对照其自己的 tag/源码与发布清单；当前 RC 候选只对照当前 RC 源码，不能拿它要求公共稳定包同步更新。本轮保留公共下载链接，不发布尚未审核的 RC，不把本地候选或成功构建等同于已发布。

需要 JDK 21、Python 3.12、Android SDK platform 36.1 / build-tools 36.0.0。
从仓库根目录运行，设置 `JAVA_HOME`、`ANDROID_HOME` 和 `ANDROID_SDK_ROOT`：

```sh
python scripts/release_artifacts.py build --variant debug --output artifacts/local-debug
```

首次构建会下载 Gradle/依赖，通常数分钟；缓存后通常 1–3 分钟。成功时打印 APK 名称、SHA-256、候选类型；失败返回非零，不能继续分发。
输出为 APK、`manifest.json`、`SHA256SUMS.txt` 和候选说明。目录已有不同 APK 时拒绝覆盖，另选输出目录。

正式构建通过环境变量提供外部签名：
`SEETOUCH_KEYSTORE`、`SEETOUCH_STORE_PASSWORD`、`SEETOUCH_KEY_ALIAS`、`SEETOUCH_KEY_PASSWORD`。
文件、口令不能进入仓库；CI 用受保护的文件/掩码变量，保留已有发布身份。

```sh
python scripts/release_artifacts.py build --variant release --require-release --tag v1.6.0-rc.1 --output artifacts/local-release
```

缺少签名变量会在构建前失败。签名与旧安装包不同不能覆盖升级；新身份的候选必须明确标记，不能冒充原正式签名。
脚本不创建或上传密钥，不创建 GitLab tag/Release，不修改成功门禁。

单独核对已经构建的包：

```sh
python scripts/release_artifacts.py verify --apk android/app/build/outputs/apk/debug/app-debug.apk --output artifacts/verified-debug
```

脚本使用官方 aapt/apksigner 验证包名、版本、双 ABI、签名和 ZIP CRC；将 APK 内 `assets/build-provenance.json` 与当前源码清单逐项比较，包括 Kotlin、资源、Manifest、核心 Python、Android Python 桥、Gradle 配置和版本文件。
此外逐项检查真正的 `assets/chaquopy/app.imy`：核心及 Android 桥的 `.pyc` 与当前源码用同版本 Python 3.12、默认优化级别 0 编译后的 code object 递归比较，仅规范化构建路径，不执行 APK 字节码；包内非 Python 文件（包括 debugger 静态资源、评测 JSON）逐字节核对。仅更新清单却仍打包旧代码、缺模块或多出未登记文件都会失败。编译器版本不同会明确拒绝，须使用匹配的 Python 环境复核。
缺项、多项、内容变化、旧版本、错误 tag、未签名包及冒充 release 的 debug 包都失败。来源清单证明被比较源码的一致性，不能单独证明功能、真机兼容或可重复字节构建。

`.gitlab-ci.yml` 在 push/MR 执行 Ruff、两套 Python SDK 测试、核心覆盖率、mock 评测、Android JVM 覆盖率、APK/测试 APK 编译和 Lint。
tag job 另构建外部签名 release 包；`assembleDebugAndroidTest` 仅编译测试 APK，实际 instrumentation 结果另行记录。
CI 是否具备可运行 Runner、项目是否启用成功门禁以及是否完成他人评审，必须按 GitLab 当时状态核对。
Linux CI bootstrap 仅允许在项目内的专用 SDK 目录安装；外部 `ANDROID_HOME` 或项目根目录会在网络访问前拒绝，避免修改个人 SDK。普通本地构建/验证仍可使用用户明确指定的已有 SDK。
