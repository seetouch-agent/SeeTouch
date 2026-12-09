# Release 构建开启 R8 后的保留规则。
#
# 关键约束：Chaquopy 未启用 staticProxy，Python 侧按类名/方法名反射调用 Kotlin
# （见 android/app/src/main/python/seetouchapp/*_entry.py 与
# seetouch/device/android_native/controller.py 中的 `from com.seetouch.app.bridge import
# DeviceBridge`）。这些符号在 Java 代码里没有静态引用，R8 会把它们删掉或改名。

# Python ↔ Kotlin 桥接层：整包保留
-keep class com.seetouch.app.bridge.** { *; }

# Chaquopy 运行时本身通过反射与 JNI 交互
-keep class com.chaquo.python.** { *; }
-dontwarn com.chaquo.python.**

# Shizuku: ShizukuProvider 在 Manifest 中声明、由系统通过类名实例化；
# IShizukuService/IRemoteProcess 参与 binder 跨进程调用。整包保留作为防御，
# 避免 R8 裁剪/内联影响 provider 的 attachInfo 与 AIDL Stub。
-keep class rikka.shizuku.** { *; }
-keep class moe.shizuku.** { *; }
-dontwarn moe.shizuku.**

# Chaquopy 会按 Java 反射访问 Python 传进来的对象
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}
