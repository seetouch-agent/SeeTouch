"""app_launcher 单测(应用名优先策略)。

不依赖真实 uiautomator2 / 真实手机;通过函数注入模拟 device 行为,
应用索引用 StaticAppIndexSource 注入。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from seetouch.device.android.app_index import AppIndexEntry, StaticAppIndexSource
from seetouch.device.android.app_launcher import is_package_like
from seetouch.device.base import (
    OpenAppNeedsVisual,
    OpenAppNotFound,
    OpenAppNotInstalled,
)


def test_is_package_like_positive():
    assert is_package_like("tv.danmaku.bili")
    assert is_package_like("com.taobao.taobao")
    assert is_package_like("a.b")


def test_is_package_like_negative():
    assert not is_package_like("哔哩哔哩")
    assert not is_package_like("bilibili")
    assert not is_package_like(".tv.bili")
    assert not is_package_like("")


INDEX_ENTRIES = [
    AppIndexEntry(label="哔哩哔哩", package="tv.danmaku.bili"),
    AppIndexEntry(label="淘宝", package="com.taobao.taobao"),
    AppIndexEntry(label="设置", package="com.android.settings"),
    AppIndexEntry(label="高德地图", package="com.autonavi.minimap"),
    AppIndexEntry(label="百度地图", package="com.baidu.BaiduMap"),
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """每个测试用临时 home 目录避免污染真实 learned cache。"""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    import importlib

    from seetouch.device.android import app_launcher
    importlib.reload(app_launcher)

    started: list[str] = []
    home_called: list[bool] = []
    installed = [e.package for e in INDEX_ENTRIES] + ["com.foo.bar"]

    def make(index_entries=INDEX_ENTRIES, with_index=True):
        return app_launcher.AppLauncher(
            installed_packages_getter=lambda: installed,
            start_app=lambda pkg: started.append(pkg),
            go_home=lambda: home_called.append(True),
            index_source=StaticAppIndexSource(index_entries) if with_index else None,
        )

    return make, started, home_called, installed, app_launcher


def test_exact_label_hit(env):
    """应用名精确命中:直接启动,不写 learned cache。"""
    make, started, home, _, mod = env
    launcher = make()
    assert launcher.open("哔哩哔哩") == "tv.danmaku.bili"
    assert started == ["tv.danmaku.bili"]
    assert home == []
    assert not mod.LEARNED_CACHE_PATH.exists()


def test_resolution_has_no_launch_home_or_learning_side_effect(env):
    make, started, home, _, mod = env
    launcher = make()
    assert launcher.resolve("哔哩哔哩") == "tv.danmaku.bili"
    assert launcher.resolve("不存在") is None
    assert started == [] and home == []
    assert not mod.LEARNED_CACHE_PATH.exists()


def test_resolved_dispatch_never_switches_to_another_candidate(env):
    make, started, home, installed, _ = env
    launcher = make()
    package = launcher.resolve("哔哩哔哩")
    installed.remove(package)
    with pytest.raises(OpenAppNotFound):
        launcher.open_resolved(package)
    assert started == [] and home == []


def test_exact_label_hit_normalized(env):
    """归一化匹配:空格/大小写差异不影响命中。"""
    make, started, _, _, _ = env
    launcher = make([AppIndexEntry(label="Bilibili", package="tv.danmaku.bili")])
    assert launcher.open("bilibili") == "tv.danmaku.bili"
    assert started == ["tv.danmaku.bili"]


def test_unique_substring_launches_and_learns(env):
    """唯一子串命中(关键词):直接启动,并回写 learned cache。"""
    make, started, _, _, mod = env
    launcher = make()
    assert launcher.open("哔哩") == "tv.danmaku.bili"
    assert started == ["tv.danmaku.bili"]
    cache = json.loads(mod.LEARNED_CACHE_PATH.read_text(encoding="utf-8"))
    assert cache["哔哩"] == "tv.danmaku.bili"


def test_ambiguous_raises_not_found_with_suggestions(env):
    """多个子串候选(地图):不猜,携带候选反馈给模型。"""
    make, started, home, _, _ = env
    launcher = make()
    with pytest.raises(OpenAppNotFound) as exc_info:
        launcher.open("地图")
    assert started == []
    assert home == []  # 候选反馈不回桌面
    labels = exc_info.value.suggestions
    assert "高德地图" in labels and "百度地图" in labels


def test_no_match_raises_not_found_empty_suggestions(env):
    """完全不相关的名字:OpenAppNotFound 且候选为空。"""
    make, started, _, _, _ = env
    launcher = make()
    with pytest.raises(OpenAppNotFound) as exc_info:
        launcher.open("qqqzzzz不存在的应用wwww")
    assert started == []
    assert exc_info.value.suggestions == []


def test_package_direct_still_works(env):
    """package 直通保留(内部调用兼容),不经索引。"""
    make, started, _, _, _ = env
    launcher = make()
    assert launcher.open("com.foo.bar") == "com.foo.bar"
    assert started == ["com.foo.bar"]


def test_package_like_not_installed_raises_explicit_error(env):
    """包名格式且实时包列表没有:明确报未安装,不启动也不走视觉兜底。"""
    make, started, home, _, _ = env
    launcher = make()
    with pytest.raises(OpenAppNotInstalled) as exc_info:
        launcher.open("com.missing.app")
    assert exc_info.value.request == "com.missing.app"
    assert exc_info.value.package == "com.missing.app"
    assert started == []
    assert home == []


def test_stale_index_entry_reports_not_installed(env):
    """索引里还有条目但包已卸载:不尝试启动,直接报未安装。"""
    make, started, home, installed, _ = env
    installed.remove("tv.danmaku.bili")
    launcher = make()
    with pytest.raises(OpenAppNotInstalled) as exc_info:
        launcher.open("哔哩哔哩")
    assert exc_info.value.package == "tv.danmaku.bili"
    assert started == []
    assert home == []


def test_open_resolved_launches_approved_package(env):
    """已批准的目标包直接启动。"""
    make, started, _, _, _ = env
    make().open_resolved("com.foo.bar")
    assert started == ["com.foo.bar"]


def test_open_resolved_reports_not_installed(env):
    """已批准包在派发时已不在实时包列表:报未安装,不尝试启动。"""
    make, started, _, installed, _ = env
    installed.remove("tv.danmaku.bili")
    launcher = make()
    with pytest.raises(OpenAppNotInstalled) as exc_info:
        launcher.open_resolved("tv.danmaku.bili")
    assert exc_info.value.package == "tv.danmaku.bili"
    assert started == []


def test_no_index_falls_back_to_visual(env):
    """无索引可用(PC 端无 applist.json):回桌面 + OpenAppNeedsVisual。"""
    make, started, home, _, _ = env
    launcher = make(with_index=False)
    with pytest.raises(OpenAppNeedsVisual):
        launcher.open("哔哩哔哩")
    assert started == []
    assert home == [True]


def test_empty_index_falls_back_to_visual(env):
    """索引源存在但为空(applist.json 缺失):同样走视觉兜底。"""
    make, started, home, _, _ = env
    launcher = make(index_entries=[])
    with pytest.raises(OpenAppNeedsVisual):
        launcher.open("哔哩哔哩")
    assert started == []
    assert home == [True]


def test_learn_from_visual_writes_cache(env):
    """视觉兜底成功后,Runner 会调用 learn_from_visual 回写 cache。"""
    make, _, _, _, mod = env
    launcher = make()
    launcher.learn_from_visual("超级冷门app", "com.weird.app")
    cache = json.loads(mod.LEARNED_CACHE_PATH.read_text(encoding="utf-8"))
    assert cache["超级冷门app"] == "com.weird.app"


def test_learned_cache_used_on_next_open(env):
    """learn 之后,下次 open 同样的请求,直接走 learned 路径。"""
    make, started, _, installed, _ = env
    launcher = make()
    installed.append("com.weird.app")
    launcher.learn_from_visual("超级冷门app", "com.weird.app")
    assert launcher.open("超级冷门app") == "com.weird.app"
    assert started == ["com.weird.app"]


def test_learn_from_visual_ignores_empty(env):
    """空 request 或空 package 不应写入 cache。"""
    make, _, _, _, mod = env
    launcher = make()
    launcher.learn_from_visual("", "com.x")
    launcher.learn_from_visual("x", "")
    assert not mod.LEARNED_CACHE_PATH.exists()


def test_exact_launch_does_not_auto_learn(env):
    """精确命中/包名直通启动成功不写 cache,只有强模糊与视觉兜底才写。"""
    make, _, _, _, mod = env
    launcher = make()
    launcher.open("哔哩哔哩")
    launcher.open("com.foo.bar")
    assert not mod.LEARNED_CACHE_PATH.exists()


# ==================== #94 启动未确认 vs 未安装 ====================


def test_installed_but_slow_foreground_raises_unverified(env):
    """包已安装但超时未确认前台 -> launch_unverified,不能报未安装。

    复现 #94:冷启动超过旧的 3s 阈值时,原来会映射成 app_not_installed,
    模型因此换关键词重试甚至放弃任务。
    """
    make, started, home, _, _ = env
    from seetouch.device.base import OpenAppLaunchUnverified

    launcher = app_launcher_with_verifier(make, verify=lambda _pkg: False, timeout=10.0)
    with pytest.raises(OpenAppLaunchUnverified) as exc_info:
        launcher.open("哔哩哔哩")

    exc = exc_info.value
    assert exc.package == "tv.danmaku.bili"
    assert exc.timeout == 10.0
    assert "unverified" in exc.message
    # 启动指令确实下发过,且没有回桌面/切换候选
    assert started == ["tv.danmaku.bili"]
    assert home == []


def test_unverified_is_not_an_installed_miss(env):
    """launch_unverified 不能被 OpenAppNotInstalled 捕获路径当成未安装。"""
    make, _, _, _, _ = env
    from seetouch.device.base import OpenAppLaunchUnverified, OpenAppNotInstalled

    launcher = app_launcher_with_verifier(make, verify=lambda _pkg: False, timeout=10.0)
    with pytest.raises(OpenAppLaunchUnverified):
        launcher.open("哔哩哔哩")
    # 两者是兄弟类型,捕获"未安装"不会误吞"未确认"
    assert not issubclass(OpenAppLaunchUnverified, OpenAppNotInstalled)


def test_verify_success_returns_package(env):
    """验证成功时正常返回,不受新逻辑影响。"""
    make, started, _, _, _ = env
    launcher = app_launcher_with_verifier(make, verify=lambda _pkg: True, timeout=10.0)
    assert launcher.open("哔哩哔哩") == "tv.danmaku.bili"
    assert started == ["tv.danmaku.bili"]


def test_default_verify_timeout_is_generous():
    """默认等待前台的时间要明显长于旧的 3s,否则冷启动仍会误判。"""
    from seetouch.device.android.app_launcher import DEFAULT_LAUNCH_VERIFY_TIMEOUT

    assert DEFAULT_LAUNCH_VERIFY_TIMEOUT >= 8.0


def test_verify_launch_polls_until_fourth_second(monkeypatch):
    """current_app 第 4 秒才返回包名时仍应判定成功(旧 3s 阈值会失败)。

    直接测 controller 的 _verify_launch 轮询逻辑,用假时钟避免真的睡 4s。
    """
    from seetouch.device.android import controller as controller_mod

    class FakeClock:
        def __init__(self):
            self.now = 0.0

        def time(self):
            return self.now

        def sleep(self, seconds):
            self.now += seconds

    clock = FakeClock()
    monkeypatch.setattr(controller_mod.time, "time", clock.time)
    monkeypatch.setattr(controller_mod.time, "sleep", clock.sleep)

    class FakeDevice:
        def app_current(self):
            # 第 4 秒前还在桌面/启动画面
            return {"package": "com.miui.home" if clock.now < 4.0 else "com.android.settings"}

    obj = controller_mod.AndroidController.__new__(controller_mod.AndroidController)
    obj._d = FakeDevice()

    assert obj._verify_launch("com.android.settings") is True
    assert clock.now >= 4.0


def app_launcher_with_verifier(make, verify, timeout):
    """在 env fixture 的 AppLauncher 基础上替换 verify_launch / verify_timeout。

    索引与安装列表沿用 fixture,保证"已安装"这一前提成立。
    """
    base = make()
    return type(base)(
        installed_packages_getter=base._get_installed,
        start_app=base._start_app,
        go_home=base._go_home,
        verify_launch=verify,
        index_source=base._index._source if base._index is not None else None,
        verify_timeout=timeout,
    )
