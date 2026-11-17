# APK 构建与发布候选

`version.properties` 是 Android versionName/versionCode 的唯一入口，界面读取 BuildConfig。
本分支为 **1.7.2 / 11**。公共 **1.4 稳定发布线**与开发 **1.5.1**、当前候选源码可以分开推进；Issue #29 的关闭理由是有意保留这种发布节奏。版本不同本身不表示公共稳定包失效，也不能据此宣称稳定包包含当前开发功能。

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
python scripts/release_artifacts.py build --variant release --require-release --tag v1.7.2 --output artifacts/local-release
```

缺少签名变量会在构建前失败。签名与旧安装包不同不能覆盖升级；新身份的候选必须明确标记，不能冒充原正式签名。
脚本不创建或上传密钥，不创建 GitLab tag/Release，不修改成功门禁。

release 构建固定三条出货配置，全部由校验脚本强制：

- **R8 + 资源收缩**（`optimization { enable = true }`，AGP 9 需 `android.r8.gradual.support=true`）。
  Chaquopy 按类名反射调用 `com.seetouch.app.bridge.**`，keep 规则见 `android/app/proguard-rules.pro`。
- **仅 arm64-v8a**：Chaquopy 只读 `defaultConfig` 的 `abiFilters`，因此构建时加 `-PdeviceOnlyAbi=true`；
  不加该属性（debug/本地模拟器）为 arm64-v8a + x86_64。校验脚本按变体断言 ABI，release 出现 x86_64 直接失败。
- **体积只记录、不阻断**：构建结果与 `manifest.json` 记录总字节数和 `size_categories`
  （chaquopy/native/dex/res 等分类）；超过 60 MiB 参考线只打印提示，不会让构建失败。
  确需硬门禁时显式传 `--max-bytes <字节>`。

体积构成可用 `python scripts/apk_size_report.py <apk> --top 10` 单独查看。

上传蒲公英（API Key 只从环境变量读，不写入仓库和 manifest）：

```sh
PGYER_API_KEY=... python scripts/upload_pgyer.py \
  artifacts/local-release/SeeTouch-1.7.2-release.apk --description "1.7.2" \
  --output artifacts/pgyer.json
```

脚本输出安装页地址与二维码地址；安装页自带“微信内用浏览器打开”引导，手机免代理可访问。
本机 venv 的 Python 3.11 若报 `CERTIFICATE_VERIFY_FAILED`，换用系统 Python 3.12 执行上传；这只是证书链问题，不影响构建与校验。

## 更新蒲公英上的版本

安装页 `https://www.pgyer.com/seetouch` 与二维码地址由蒲公英账号下该应用的短链决定，**上传新版本不会改变这两个地址**：同一页面始终展示最新上传的包，旧包保留在历史版本里。因此更新蒲公英渠道不需要改 README 里的链接，只需按下面的步骤发布。

1. **改版本号**：编辑 `release/version.properties`，`versionName` 与 `versionCode` 同时递增。Android 只用 `versionCode` 判断能否覆盖升级；只改 `versionName` 的包在手机上可能装不上。
2. **正式签名构建**（四个 `SEETOUCH_*` 环境变量指向 keystore，文件与口令不进入仓库）：

   ```sh
   python scripts/release_artifacts.py build --variant release --require-release \
     --tag v1.7.3 --output artifacts/local-release
   ```

   输出目录已有同名 APK 时会拒绝覆盖，换一个输出目录。
3. **复核制品**：构建脚本已强制包名、版本、`minSdk 30 / targetSdk 36`、单 arm64 ABI、签名与包内 Python 源码一致性；需要单独核对时用 `verify --variant release --require-release`。
4. **上传**（API Key 只从环境变量读取，不写进命令参数、脚本或 manifest）：

   ```sh
   PGYER_API_KEY=... python scripts/upload_pgyer.py \
     artifacts/local-release/SeeTouch-1.7.3-release.apk \
     --description "1.7.3：本次更新说明" --output artifacts/pgyer.json
   ```

   `--description` 会显示在安装页的更新说明里；`artifacts/pgyer.json` 记录安装页、二维码、构建号，不含 API Key。
5. **核对**：用手机扫码打开安装页，确认版本号、体积与更新说明是刚上传的包；再确认二维码地址与 README 中的一致。
6. **同步文档**：更新 README 与 [Android 指南](../android/README.md) 里的版本号和体积描述。

升级规则：

- 同一签名 + `versionCode` 更大：用户可直接覆盖安装，不需要卸载，数据保留。
- 签名变化（例如 Debug 包换正式签名包）：必须卸载重装，本地数据会丢失；README 需注明。
- 蒲公英保留历史构建，回滚时重新上传旧包或使用历史版本链接，不修改短链。

单独核对已经构建的包：

```sh
python scripts/release_artifacts.py verify --apk android/app/build/outputs/apk/debug/app-debug.apk --output artifacts/verified-debug
```

脚本使用官方 aapt/apksigner 验证包名、版本、`minSdk 30 / targetSdk 36`、按变体的 ABI 策略、签名和 ZIP CRC；将 APK 内 `assets/build-provenance.json` 与当前源码清单逐项比较，包括 Kotlin、资源、Manifest、核心 Python、Android Python 桥、Gradle 配置和版本文件。
此外逐项检查真正的 `assets/chaquopy/app.imy`：核心及 Android 桥的 `.pyc` 与当前源码用同版本 Python 3.12、默认优化级别 0 编译后的 code object 递归比较，仅规范化构建路径，不执行 APK 字节码；包内非 Python 文件（包括 debugger 静态资源、评测 JSON）逐字节核对。仅更新清单却仍打包旧代码、缺模块或多出未登记文件都会失败。编译器版本不同会明确拒绝，须使用匹配的 Python 环境复核。
缺项、多项、内容变化、旧版本、错误 tag、未签名包及冒充 release 的 debug 包都失败。来源清单证明被比较源码的一致性，不能单独证明功能、真机兼容或可重复字节构建。

`.gitlab-ci.yml` 在 push/MR 执行 Ruff、两套 Python SDK 测试、核心覆盖率、mock 评测、Android JVM 覆盖率、APK/测试 APK 编译和 Lint。
tag job 另构建外部签名 release 包；`assembleDebugAndroidTest` 仅编译测试 APK，实际 instrumentation 结果另行记录。
CI 是否具备可运行 Runner、项目是否启用成功门禁以及是否完成他人评审，必须按 GitLab 当时状态核对。
Linux CI bootstrap 仅允许在项目内的专用 SDK 目录安装；外部 `ANDROID_HOME` 或项目根目录会在网络访问前拒绝，避免修改个人 SDK。普通本地构建/验证仍可使用用户明确指定的已有 SDK。
