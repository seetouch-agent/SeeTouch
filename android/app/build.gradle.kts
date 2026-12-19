import java.util.Properties
import java.security.MessageDigest

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.chaquopy)
    alias(libs.plugins.kotlin.compose)
    jacoco
}

val releaseVersion = Properties().apply {
    rootProject.file("../release/version.properties").inputStream().use { load(it) }
}

// 把仓库根目录的 seetouch/ Python 包同步进构建目录，作为 Chaquopy 的源码目录之一。
// PC 端更新 Python 代码后重新构建 APK 即自动同步，seetouch/ 是唯一事实来源。
val syncSeetouchPython = tasks.register<Sync>("syncSeetouchPython") {
    from(rootProject.file("../seetouch")) {
        into("seetouch")
    }
    exclude("**/__pycache__/**")
    into(layout.buildDirectory.dir("seetouch-python-src"))
}

tasks.named("preBuild") {
    dependsOn(syncSeetouchPython)
}

// Chaquopy 的 Python 源码合并任务读取上面 Sync 的产物，需显式声明依赖
tasks.matching { it.name.matches(Regex("merge\\w+PythonSources")) }.configureEach {
    dependsOn(syncSeetouchPython)
}

android {
    namespace = "com.seetouch.app"
    compileSdk {
        version = release(36) {
            minorApiLevel = 1
        }
    }

    defaultConfig {
        applicationId = "com.seetouch.app"
        minSdk = 30
        targetSdk = 36
        versionCode = releaseVersion.getProperty("versionCode").toInt()
        versionName = releaseVersion.getProperty("versionName")

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"

        ndk {
            // Chaquopy 17 只读 defaultConfig 与 productFlavor 的 abiFilters，
            // 忽略 buildType，所以 ABI 只能在这里按属性切换：
            //   默认            = arm64-v8a + x86_64（debug/模拟器/CI 冒烟）
            //   -PdeviceOnlyAbi = 只打 arm64-v8a（对外发布包，见 scripts/release_artifacts.py）
            val deviceOnly = providers.gradleProperty("deviceOnlyAbi").orNull == "true"
            abiFilters += if (deviceOnly) {
                listOf("arm64-v8a")
            } else {
                listOf("arm64-v8a", "x86_64")
            }
        }
    }

    signingConfigs {
        if (!System.getenv("SEETOUCH_KEYSTORE").isNullOrBlank()) {
            create("releaseExternal") {
                storeFile = file(System.getenv("SEETOUCH_KEYSTORE"))
                storePassword = System.getenv("SEETOUCH_STORE_PASSWORD")
                keyAlias = System.getenv("SEETOUCH_KEY_ALIAS")
                keyPassword = System.getenv("SEETOUCH_KEY_PASSWORD")
            }
        }
    }
    buildTypes {
        debug {
            enableUnitTestCoverage = true
            enableAndroidTestCoverage = true
        }
        release {
            isDebuggable = false
            signingConfig = signingConfigs.findByName("releaseExternal")
            optimization {
                enable = true
            }
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    testCoverage { jacocoVersion = "0.8.13" }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
}

// Every production Kotlin source belongs to one explicit coverage scope. New
// sources fail validation until classified; no misspelled glob can shrink the gate.
// Business persistence/settings remain in the core denominator even where they
// have a thin Android constructor. Android lifecycle/Compose/Chaquopy adapters
// are reported separately and exercised by the emulator instrumentation suite.
val coreSources = listOf(
    "appindex/AppEntry.kt", "appindex/AppIndexJson.kt", "appindex/AppIndexProvider.kt",
    "device/AccessibilityGuidance.kt", "device/AccessibilityRecovery.kt",
    "device/ScreenSafety.kt", "device/SensitiveScreenDetector.kt", "device/UiNodeFlags.kt",
    "device/BiliResultCards.kt", "device/BiliWindowTrail.kt",
    "export/AppIndexExporter.kt", "export/FileAppIndexExporter.kt",
    "history/HistoryExportFiles.kt", "history/HistoryModels.kt", "history/HistoryPresentation.kt",
    "overlay/OverlayOperationGate.kt", "overlay/OverlayVisibility.kt", "settings/AppSettings.kt",
    "settings/HostAccount.kt",
    "task/ConfirmationGate.kt", "task/CredentialPrivacy.kt", "task/NotificationContent.kt",
    "task/QuestionWaiter.kt", "task/RecoveryCandidate.kt", "task/RecoveryPolicy.kt",
    "task/TaskControl.kt", "task/TaskProgress.kt", "task/TaskResult.kt",
    "task/TaskResultStore.kt", "task/TaskScreenPolicy.kt", "task/TaskState.kt",
    "ui/ScreenshotViewport.kt", "ui/SystemBars.kt"
)
val androidSources = listOf(
    "SeeTouchApplication.kt", "appindex/PackageManagerAppIndexProvider.kt", "bridge/DeviceBridge.kt", "device/AccessibilityRestore.kt",
    "device/AccessibilityStatus.kt", "device/DocumentRows.kt", "device/SeeTouchAccessibilityService.kt", "device/ShizukuBridge.kt",
    "diag/PythonSelfTestActivity.kt", "diag/TaskRunActivity.kt", "export/LogcatAppIndexExporter.kt", "helper/AppListExportActivity.kt",
    "history/HistoryCleanupBootReceiver.kt", "history/HistoryCleanupScheduler.kt", "history/HistoryCleanupService.kt", "history/HistoryClient.kt",
    "overlay/FloatingTaskEntry.kt", "overlay/TaskProgressOverlay.kt", "task/AgentMemory.kt", "task/ResultSpeaker.kt",
    "task/SystemInterruptionMonitor.kt", "task/TaskController.kt", "task/TaskExecutionService.kt", "ui/AccessibilityOnboarding.kt",
    "ui/AgentMemoryScreen.kt", "ui/ConfirmationCard.kt", "ui/ConnectionTestButton.kt", "ui/HistoryScreen.kt",
    "ui/HostLoginActivity.kt", "ui/MainActivity.kt", "ui/MarkedScreenshotView.kt", "ui/RecoveryScreen.kt",
    "ui/ResultCard.kt", "ui/SeeTouchTheme.kt", "ui/TaskInteractionControls.kt", "ui/VoiceReplyActivity.kt",

)
check(coreSources.size == coreSources.toSet().size) { "Duplicate core coverage sources" }
check(androidSources.size == androidSources.toSet().size) { "Duplicate Android coverage sources" }
val coverageSourceRoot = file("src/main/java/com/seetouch/app")
val declaration = Regex("(?m)^(?:(?:data|enum|sealed|internal|private|open|abstract)\\s+)*(?:class|object|interface)\\s+(\\w+)")
val topLevelFunction = Regex("(?m)^(?:(?:private|internal|public|suspend|inline|tailrec)\\s+)*fun\\s+")
val coreTypes = coreSources.flatMap { relative ->
    val source = coverageSourceRoot.resolve(relative)
    check(source.isFile) { "Missing core source: $relative" }
    val contents = source.readText()
    val prefix = "com/seetouch/app/" + relative.substringBeforeLast('/', "") + "/"
    declaration.findAll(contents).map { prefix + it.groupValues[1] }.toList() +
        if (topLevelFunction.containsMatchIn(contents)) listOf(prefix + source.nameWithoutExtension + "Kt") else emptyList()
}.distinct()
val coreClasses = coreTypes.flatMap { listOf("$it.class", "${it}\$*.class") }
val coverageRoots = listOf(
    layout.buildDirectory.dir("intermediates/javac/debug/compileDebugJavaWithJavac/classes"),
    layout.buildDirectory.dir("tmp/kotlin-classes/debug"),
    layout.buildDirectory.dir("intermediates/built_in_kotlinc/debug/compileDebugKotlin/classes")
)
val coreClassFiles = files(coverageRoots.map { location -> fileTree(location) { include(coreClasses) } })
val androidClassFiles = files(coverageRoots.map { location -> fileTree(location) {
    include("com/seetouch/app/**/*.class")
    exclude(coreClasses)
    exclude("**/BuildConfig.class", "**/R.class", "**/R\$*.class")
} })
val coverageExecution = files(layout.buildDirectory.file(
    "outputs/unit_test_code_coverage/debugUnitTest/testDebugUnitTest.exec"
)).builtBy("testDebugUnitTest")
val androidCoverageExecution = files(coverageExecution,
    fileTree(layout.buildDirectory.dir("outputs/code_coverage")) { include("**/*.ec") })
val validateCoverageScope = tasks.register("validateCoverageScope") {
    dependsOn("testDebugUnitTest")
    doLast {
        val actual = fileTree(coverageSourceRoot) { include("**/*.kt") }.files
            .map { it.relativeTo(coverageSourceRoot).invariantSeparatorsPath }.toSet()
        check(coreSources.intersect(androidSources.toSet()).isEmpty()) { "Coverage source scopes overlap" }
        check(actual == (coreSources + androidSources).toSet()) {
            "Unclassified sources=${actual - coreSources - androidSources}; missing sources=${(coreSources + androidSources) - actual}"
        }
        val rows = mutableListOf<String>()
        (coreSources.sorted().map { "SOURCE\tcore\t$it" } + androidSources.sorted().map { "SOURCE\tandroid\t$it" }).forEach {
            logger.lifecycle(it); rows.add(it)
        }
        coreTypes.forEach { type ->
            val resolved = coreClassFiles.files.filter {
                val path = it.invariantSeparatorsPath
                path.endsWith("/$type.class") || path.contains("/$type\$")
            }
            logger.lifecycle("CORE_CLASS\t$type\t${resolved.size}")
            rows.add("CORE_CLASS\t$type\t${resolved.size}")
            check(resolved.isNotEmpty()) { "No compiled class resolved for core type $type" }
        }
        check(coverageExecution.files.any { it.isFile && it.length() > 0 }) { "No JVM coverage execution data" }
        val target = layout.buildDirectory.file("reports/jacoco/coverage-scope.tsv").get().asFile
        target.parentFile.mkdirs(); target.writeText(rows.joinToString("\n") + "\n")
    }
}
val coreCoverage = tasks.register<JacocoReport>("coreCoverageReport") {
    dependsOn(validateCoverageScope)
    classDirectories.setFrom(coreClassFiles)
    sourceDirectories.setFrom(files("src/main/java"))
    executionData.setFrom(coverageExecution)
    reports { xml.required = true; html.required = true }
}
tasks.register<JacocoCoverageVerification>("coreCoverageCheck") {
    dependsOn(coreCoverage)
    classDirectories.setFrom(coreClassFiles)
    sourceDirectories.setFrom(files("src/main/java"))
    executionData.setFrom(coverageExecution)
    violationRules { rule { limit { counter = "LINE"; minimum = "0.70".toBigDecimal() } } }
}
tasks.register<JacocoReport>("androidLifecycleCoverageReport") {
    dependsOn(validateCoverageScope)
    classDirectories.setFrom(androidClassFiles)
    sourceDirectories.setFrom(files("src/main/java"))
    executionData.setFrom(androidCoverageExecution)
    reports { xml.required = true; html.required = true }
    doFirst { logger.lifecycle("Android lifecycle/UI/bridge report: JVM data plus available emulator .ec; this report has no JVM-only acceptance claim.") }
}

// Build provenance is generated from an explicit allowlist; credentials and
// local runtime/configuration files are never included in the APK.
val provenanceAssets = layout.buildDirectory.dir("generated/memberEAssets")
val provenanceInputs = rootProject.fileTree("..") {
    include("seetouch/**", "android/app/src/main/**")
    include("android/**/*.gradle.kts", "android/gradle/libs.versions.toml", "release/version.properties")
    include("android/gradle.properties", "android/gradle/wrapper/gradle-wrapper.properties")
    exclude("**/build/**", "**/.gradle/**", "**/__pycache__/**")
}
val buildProvenance = tasks.register("writeBuildProvenance") {
    inputs.files(provenanceInputs)
    outputs.dir(provenanceAssets)
    doLast {
        val base = rootProject.projectDir.parentFile.toPath()
        val rows = provenanceInputs.files.sortedBy { base.relativize(it.toPath()).toString().replace('\\', '/') }.map { f ->
            val name = base.relativize(f.toPath()).toString().replace('\\', '/')
            val hash = MessageDigest.getInstance("SHA-256").digest(f.readBytes()).joinToString("") { "%02x".format(it) }
            "\"$name\":\"$hash\""
        }
        val target = provenanceAssets.get().file("build-provenance.json").asFile
        target.parentFile.mkdirs()
        target.writeText("{\"schema_version\":1,\"version_name\":\"${releaseVersion.getProperty("versionName")}\",\"version_code\":${releaseVersion.getProperty("versionCode")},\"inputs\":{${rows.joinToString(",")}}}")
    }
}
android.sourceSets.getByName("main").assets.directories.add(provenanceAssets.get().asFile.absolutePath)
tasks.named("preBuild") { dependsOn(buildProvenance) }
tasks.matching { it.name.matches(Regex("merge\\w+Assets")) }.configureEach { dependsOn(buildProvenance) }

chaquopy {
    defaultConfig {
        version = "3.12"
        pip {
            // openai 1.30.0 是最后一个不依赖 jiter(Rust 原生库,Chaquopy 无预编译 wheel)的版本;
            // pydantic 锁 1.x(纯 Python wheel),openai SDK 官方兼容 pydantic v1
            install("openai==1.30.0")
            install("pydantic==1.10.22")
            // httpx 0.28 移除了 proxies 参数,openai 1.30 仍在传
            install("httpx==0.27.2")
            install("pillow")
            install("python-dotenv>=1.0.0")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir(layout.buildDirectory.dir("seetouch-python-src"))
        }
    }
}

dependencies {
    implementation(libs.androidx.appcompat)
    implementation(libs.androidx.core.ktx)
    implementation(libs.material)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.material3)
    implementation("androidx.compose.material:material-icons-extended")
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    // #98 可选一键恢复：Shizuku binder + ContentProvider。
    // api 的 aidl 编译依赖提供 IShizukuService#newProcess，版本固定以保证 AIDL 契约。
    implementation("dev.rikka.shizuku:api:13.1.5")
    implementation("dev.rikka.shizuku:provider:13.1.5")
    testImplementation(libs.junit)
    // JVM tests need a real JSONObject rather than android.jar's stub.
    testImplementation("org.json:json:20160810")
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(libs.androidx.junit)
}
