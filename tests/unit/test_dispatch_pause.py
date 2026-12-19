from .test_recovery import Device, Model, Task, DeviceError, output, runner
from seetouch.core.exceptions import NoFocusedInput


def test_missing_focus_replans_without_uncertainty(tmp_path):
    device = Device()
    def reject(text):
        raise NoFocusedInput()
    device.type_text = reject
    requests = []
    model = Model([output("TYPE", text="demo"), output("CLICK", point=[200,300]), output()])
    result = runner(tmp_path, device, model, requests).run(Task("test"))
    assert result.completed and not requests and device.clicks == [(200,300)]
    assert "输入框" in model.instructions[1]


def test_repeated_uncertain_prediction_can_replan_but_cannot_dispatch(tmp_path):
    device = Device()
    device.click_errors = [DeviceError("lost")]
    click = output("CLICK", point=[200,300])
    requests = []
    model = Model([click, click, output()])
    result = runner(tmp_path, device, model, requests).run(Task("test"))
    assert result.completed and len(requests) == 1 and not device.clicks
    assert device.captures == 3


def test_repeated_unresolved_prediction_stops_once(tmp_path):
    device = Device()
    device.click_errors = [DeviceError("lost")]
    click = output("CLICK", point=[200,300])
    requests = []
    result = runner(tmp_path, device, Model([click]*3), requests).run(Task("test"))
    assert result.aborted_reason == "dispatch_unresolved" and len(requests) == 1
    assert not device.clicks


def test_two_distinct_lost_responses_without_progress_stop(tmp_path):
    device = Device()
    device.click_errors = [DeviceError("lost"), DeviceError("lost")]
    requests = []
    model = Model([output("CLICK", point=[200,300]), output("CLICK", point=[700,800])])
    result = runner(tmp_path, device, model, requests).run(Task("test"))
    assert result.aborted_reason == "dispatch_unresolved" and len(requests) == 1


def test_successful_different_action_allows_independent_later_recovery(tmp_path):
    device = Device()
    calls = []
    def click(x, y):
        calls.append((x,y))
        if len(calls) in (1,3):
            raise DeviceError("lost")
    device.click = click
    requests = []
    model = Model([output("CLICK", point=p) for p in ([200,300], [700,800], [200,300])] + [output()])
    result = runner(tmp_path, device, model, requests).run(Task("test"))
    assert result.completed and len(requests) == 2 and len(calls) == 3
