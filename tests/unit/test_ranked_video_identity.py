"""A headerless first video must not transfer its rank to an unrelated recommendation."""
import pytest
from seetouch.core.action import Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.safety.guard import Guard
from tests.unit.test_app_context_runner import CrossAppDevice, ScriptedReasoner, complete, open_app, trace


BILI = "tv.danmaku.bili"
NOTES = "com.omgodse.notally"
GOAL = "搜索‘关键词’，把搜索结果里第一条独立视频的完整标题保存到笔记"
LIST_TITLE = "首项视频的列表标题"
OTHER_TITLE = "另一视频的完整标题"
CANONICAL = "正片『完整』标题，与推广文案不同！"
LIST_BOUNDS = (20, 350, 400, 390)
RECOMMENDATION = (20, 500, 500, 700)


def click(point):
    return ActionOutput(action=Action("CLICK", {"point": point}))


def type_title(text):
    return ActionOutput(action=Action("TYPE", {"text": text}))


class VideoDevice(CrossAppDevice):
    def __init__(self):
        super().__init__(BILI)
        self.page = "list"
        self.taps = []
        self.writes = []

    def ui_elements(self):
        if self.app == NOTES:
            return [{"resource": "EnterTitle", "class": "EditText", "focused": True, "editable": True,
                     "text": self.focused_text(), "bounds": (20, 60, 900, 120)}]
        if self.page == "list":
            return [{"resource": "search_edit", "text": "关键词", "bounds": (30, 20, 400, 60)},
                    {"resource": "title", "class": "TextView", "package": BILI, "text": LIST_TITLE,
                     "result_role": "video", "result_title": LIST_TITLE, "result_list_start": True,
                     "bounds": LIST_BOUNDS}]
        if self.page == "headerless":
            return [{"resource": "recommendation", "class": "TextView", "package": BILI,
                     "text": "打开推荐的另一视频", "clickable": True, "bounds": RECOMMENDATION}]
        title = {"original_detail": CANONICAL, "unrelated_detail": OTHER_TITLE}[self.page]
        return [{"resource": "title", "class": "TextView", "package": BILI, "text": title,
                 "result_role": "detail", "result_title": title, "result_list_start": False,
                 "bounds": (20, 120, 500, 200)}]

    def click(self, x, y):
        width, height = self.screen_size()
        px, py = round(x * width / 1000), round(y * height / 1000)
        where = self.page
        bounds, destination = {"list": (LIST_BOUNDS, "headerless"),
                               "headerless": (RECOMMENDATION, "unrelated_detail")}[where]
        assert bounds[0] <= px < bounds[2] and bounds[1] <= py < bounds[3]
        self.taps.append((where, destination))
        self.page = destination

    def resolve_app(self, name):
        assert name == "Notally"
        return NOTES

    def open_resolved_app(self, package):
        assert package == NOTES
        self.app = package

    def type_text(self, text):
        self.writes.append((self.app, text))

    def focused_text(self):
        return self.writes[-1][1] if self.writes else ""


def engine(device, model, directory):
    return Runner(device, model, guard=Guard(request_fn=lambda _: {"approved": True}),
                  runs_dir=directory, action_settle_seconds=0)


def test_attempt_02_cannot_assign_the_recommended_video_to_first_result(tmp_path):
    # Exact device transitions, model coordinates, words and five proposals from issue #113 attempt-02.
    device = VideoDevice()
    model = ScriptedReasoner([click([500, 200]), click([260, 300]), open_app("Notally"), type_title(OTHER_TITLE),
                              complete()])
    result = engine(device, model, tmp_path).run(Task(GOAL, task_id="counterexample", max_steps=5))
    events = [e for r in trace(tmp_path, "counterexample") for e in r["interactions"]]
    assert any(e["type"] == "ranked_video_open" and e["list_title"] == LIST_TITLE for e in events)
    assert device.taps == [("list", "headerless")]
    assert not device.writes and not result.completed
    assert not any(e["type"] == "ranked_video_detail" and e.get("title") == OTHER_TITLE for e in events)


def test_passively_loaded_detail_may_have_a_completely_different_complete_title(tmp_path):
    device = VideoDevice()
    class LoadingModel(ScriptedReasoner):
        def predict(self, instruction, screenshot, history):
            output = super().predict(instruction, screenshot, history)
            if output.action.type == "WAIT":
                assert device.page == "headerless"
                device.page = "original_detail"  # The original video loads, without another navigation action.
            return output
    model = LoadingModel([click([500, 200]), ActionOutput(action=Action("WAIT", {"seconds": 0.1})),
                          open_app("Notally"), type_title(LIST_TITLE), type_title(CANONICAL), complete()])
    result = engine(device, model, tmp_path).run(Task(GOAL, task_id="valid-detail", max_steps=6))
    events = [e for r in trace(tmp_path, "valid-detail") for e in r["interactions"]]
    assert device.taps == [("list", "headerless")] and device.writes == [(NOTES, CANONICAL)]
    assert result.completed
    assert any(e["type"] == "ranked_video_detail" and e["list_title"] == LIST_TITLE
               and e["title"] == CANONICAL for e in events)
    assert any(e["type"] == "source_title_mismatch" and e["dispatched"] is False for e in events)


def test_process_restore_must_not_bind_the_unrelated_current_video(tmp_path):
    device = VideoDevice()
    first = engine(device, ScriptedReasoner([click([500, 200])]), tmp_path)
    first.start(Task(GOAL, task_id="first-epoch", max_steps=5))
    first.step()
    assert device.taps == [("list", "headerless")]
    first.session.mark_interrupted()
    first.session.summarize()
    device.page = "unrelated_detail"  # Foreground content changed while the original executor was gone.
    model = ScriptedReasoner([open_app("Notally"), type_title(OTHER_TITLE), complete(), complete(), complete()])
    result = engine(device, model, tmp_path).run(Task(GOAL, task_id="new-epoch", max_steps=5),resume_from="first-epoch")
    events = [e for r in trace(tmp_path, "new-epoch") for e in r["interactions"]]
    assert not device.writes and not result.completed
    assert not any(e["type"] == "ranked_video_detail" and e.get("title") == OTHER_TITLE for e in events)


@pytest.mark.parametrize("window_case", ["unchanged", "left_and_returned", "direct"])
def test_native_window_path_discriminates_same_interrupted_and_direct_detail(tmp_path, window_case):
    class WindowDevice(VideoDevice):
        def bili_window_marker(self):
            return 10 if self.page=="list" or window_case=="unchanged" else 11

        def bili_window_path(self, origin, current):
            if origin==current:
                return "same"
            return "changed" if window_case=="left_and_returned" else "next"

        def click(self,x,y):
            super().click(x,y)
            self.page="original_detail" if window_case=="direct" else "unrelated_detail"

    device=WindowDevice()
    title=CANONICAL if window_case=="direct" else OTHER_TITLE
    model=ScriptedReasoner([click([500,200]),open_app("Notally"),type_title(title),complete()])
    result=engine(device,model,tmp_path).run(Task(GOAL,task_id="window-path",max_steps=4))
    events=[e for r in trace(tmp_path,"window-path") for e in r["interactions"]]
    if window_case=="direct":
        assert result.completed and device.writes==[(NOTES,CANONICAL)]
        event,=[e for e in events if e["type"]=="ranked_video_detail"]
        assert event["window_path"]=="next"
    else:
        assert not device.writes and not result.completed
        assert not any(e["type"]=="ranked_video_detail" for e in events)
        if window_case=="left_and_returned":
            assert any(e["type"]=="ranked_video_invalidated" and e["reason"]=="intervening_window" for e in events)


def test_still_showing_the_search_list_after_dispatched_click_is_not_confirmed(tmp_path):
    class NoChange(VideoDevice):
        def click(self,x,y):
            super().click(x,y)
            self.page="list"

    device=NoChange()
    actions=ScriptedReasoner([click([500,200]),open_app("Notally"),type_title(OTHER_TITLE),complete()])
    result=engine(device,actions,tmp_path).run(Task(GOAL,task_id="still-list",max_steps=4))
    events=[e for row in trace(tmp_path,"still-list") for e in row["interactions"]]
    assert not device.writes and not result.completed
    assert any(e["type"]=="ranked_video_invalidated" and e["reason"]=="source_list_still_visible" for e in events)
    assert not any(e["type"]=="ranked_video_detail" for e in events)


def test_completed_identity_survives_restart_before_persisting_note(tmp_path):
    class ObservedTransition(VideoDevice):
        def bili_window_marker(self):
            return 10 if self.page=="list" else 11
        def bili_window_path(self, origin, current):
            return "same" if origin==current else "next"
    device=ObservedTransition()
    model=ScriptedReasoner([click([500,200]),open_app("Notally")])
    first=engine(device,model,tmp_path)
    first.start(Task(GOAL,task_id="known-epoch",max_steps=7))
    first.step()
    device.page="original_detail"
    first.step()
    assert device.app==NOTES
    first.session.mark_interrupted()
    first.session.summarize()
    resumed=engine(device,ScriptedReasoner([type_title(OTHER_TITLE)]),tmp_path)
    resumed.start(Task(GOAL,task_id="known-child"),resume_from="known-epoch")
    resumed.step()
    assert not device.writes
    resumed.session.mark_interrupted()
    resumed.session.summarize()
    final=engine(device,ScriptedReasoner([type_title(OTHER_TITLE),type_title(CANONICAL),complete()]),tmp_path)
    result=final.run(Task(GOAL,task_id="known-grandchild"),resume_from="known-child")
    assert result.completed and device.writes==[(NOTES,CANONICAL)]


@pytest.mark.parametrize("tab_changes", [False, True])
def test_only_a_stable_native_intro_tab_can_be_opened_on_the_same_detail(tmp_path,tab_changes):
    class TabDevice(VideoDevice):
        checks=0
        def bili_window_marker(self):
            return 10 if self.page=="list" else 11
        def bili_window_path(self,start,end):
            return "same" if start==end else "next"
        def bili_intro_tab(self,marker):
            if self.page!="headerless" or marker!=11:
                return None
            self.checks+=1
            return (150,400) if self.checks==1 or not tab_changes else None
        def ui_elements(self):
            if self.page=="headerless":
                return [{"resource":"tab_title","class":"TextView","package":BILI,"text":"简介",
                         "bounds":(90,780,210,820)},*super().ui_elements()]
            return super().ui_elements()
        def click(self,x,y):
            if self.page=="headerless" and (x,y)==(150,400):
                self.taps.append(("headerless","intro"))
                self.page="original_detail"
            else:
                super().click(x,y)

    device=TabDevice()
    model=ScriptedReasoner([click([500,200]),click([260,300]),open_app("Notally"),type_title(CANONICAL),complete()])
    result=engine(device,model,tmp_path).run(Task(GOAL,task_id="intro-path",max_steps=5))
    events=[e for r in trace(tmp_path,"intro-path") for e in r["interactions"]]
    intro=[e for e in events if e["type"]=="ranked_video_intro"]
    if tab_changes:
        assert not intro and not device.writes and not result.completed
        assert device.taps==[("list","headerless")]
    else:
        assert result.completed and device.writes==[(NOTES,CANONICAL)]
        assert device.taps==[("list","headerless"),("headerless","intro")]
        first,=[e for e in events if e["type"]=="ranked_video_open"]
        assert len(intro)==1 and intro[0]["click_id"]==first["click_id"]
        assert intro[0]["point"]==[150,400] and intro[0]["window_path"]=="same"
