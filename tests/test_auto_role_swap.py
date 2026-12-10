import pytest

import AutoRoleSwap as role_swap_module
from AutoRoleSwap import AutoRoleSwap, plan_step


class StopMonitor(BaseException):
    pass


class FakeResponse:
    def __init__(self, data=None, status_code=200, text="{}"):
        self.data = data
        self.status_code = status_code
        self.text = text

    def json(self):
        return self.data


def session(my_position, swaps=(), game_id=1, team=None):
    """A champ-select session where the local player is cell 0."""
    team = team or {
        0: my_position,
        1: "TOP",
        2: "JUNGLE",
        3: "MIDDLE",
        4: "BOTTOM",
        5: "UTILITY",
    }
    team = {cell: position for cell, position in team.items() if cell == 0 or position != my_position}
    return {
        "gameId": game_id,
        "localPlayerCellId": 0,
        "myTeam": [
            {"cellId": cell, "assignedPosition": position.lower()}
            for cell, position in team.items()
        ],
        "positionSwaps": [
            {"id": 100 + cell, "cellId": cell, "state": state} for cell, state in swaps
        ],
    }


def make_automation(monkeypatch, preferences=("MIDDLE", "TOP"), retry=0):
    monkeypatch.setattr(role_swap_module, "save_config", lambda _config: None)
    events = []
    automation = AutoRoleSwap(
        {
            "auto_role_swap": {
                "enabled": True,
                "preferences": list(preferences),
                "retry_interval_seconds": retry,
            }
        },
        lambda level, message: events.append((level, message)),
    )
    calls = []

    def lcu_request(method, endpoint, body):
        calls.append((method, endpoint))
        return FakeResponse()

    automation.rengar.lcu_request = lcu_request
    return automation, calls, events


def posts(calls):
    return [endpoint.rsplit("/", 2)[-2:] for method, endpoint in calls if method == "POST"]


def test_nothing_happens_in_first_choice():
    current = session("MIDDLE", [(1, "AVAILABLE"), (2, "RECEIVED")])
    assert plan_step(current, ["MIDDLE", "TOP"], set()) is None


def test_nothing_happens_without_assigned_positions():
    blind = session("", [(1, "AVAILABLE")])
    for player in blind["myTeam"]:
        player["assignedPosition"] = ""
    assert plan_step(blind, ["MIDDLE"], set()) is None


def test_requests_the_best_preferred_role_first():
    current = session("UTILITY", [(1, "AVAILABLE"), (3, "AVAILABLE"), (4, "AVAILABLE")])
    action, swap, position = plan_step(current, ["MIDDLE", "TOP"], set())
    assert (action, swap["cellId"], position) == ("request", 3, "MIDDLE")


def test_never_requests_a_worse_role():
    # TOP is the second choice, so only MIDDLE is better.
    current = session("TOP", [(3, "INVALID"), (4, "AVAILABLE"), (5, "AVAILABLE")])
    assert plan_step(current, ["MIDDLE", "TOP"], set()) is None


def test_unlisted_roles_are_never_requested():
    current = session("UTILITY", [(4, "AVAILABLE")])
    assert plan_step(current, ["MIDDLE", "TOP"], set()) is None


def test_skips_declined_players():
    current = session("UTILITY", [(1, "AVAILABLE"), (3, "AVAILABLE")])
    action, swap, _position = plan_step(current, ["MIDDLE", "TOP"], {3})
    assert (action, swap["cellId"]) == ("request", 1)


def test_exhausted_when_every_better_role_declined():
    current = session("UTILITY", [(1, "AVAILABLE"), (3, "AVAILABLE")])
    assert plan_step(current, ["MIDDLE", "TOP"], {1, 3}) == ("exhausted",)


def test_accepts_an_incoming_swap_that_improves_the_role():
    current = session("UTILITY", [(1, "RECEIVED"), (3, "AVAILABLE")])
    action, swap, position = plan_step(current, ["MIDDLE", "TOP"], set())
    assert (action, swap["cellId"], position) == ("accept", 1, "TOP")


def test_ignores_an_incoming_swap_that_does_not_improve_the_role():
    current = session("TOP", [(4, "RECEIVED")])
    assert plan_step(current, ["MIDDLE", "TOP"], set()) is None


def test_step_sends_request_then_moves_on_after_decline(monkeypatch):
    automation, calls, events = make_automation(monkeypatch)

    automation.step(session("UTILITY", [(1, "AVAILABLE"), (3, "AVAILABLE")]), now=0)
    assert posts(calls) == [["103", "request"]]
    assert ("info", "Asking MID to swap roles") in events

    calls.clear()
    automation.step(session("UTILITY", [(1, "AVAILABLE"), (3, "DECLINED")]), now=1)
    assert posts(calls) == [["101", "request"]]
    assert ("info", "MID declined the role swap") in events


def test_step_cancels_an_unanswered_request(monkeypatch):
    automation, calls, events = make_automation(monkeypatch)
    automation.step(session("UTILITY", [(1, "AVAILABLE"), (3, "AVAILABLE")]), now=0)

    calls.clear()
    automation.step(session("UTILITY", [(1, "AVAILABLE"), (3, "SENT")]), now=2)
    assert posts(calls) == []

    automation.step(
        session("UTILITY", [(1, "AVAILABLE"), (3, "SENT")]),
        now=role_swap_module.REQUEST_TIMEOUT_SECONDS,
    )
    # TOP is asked at once, even while the client still shows MID's request.
    assert posts(calls) == [["103", "cancel"], ["101", "request"]]
    assert ("info", "MID did not answer the role swap") in events


def test_step_reports_an_accepted_request(monkeypatch):
    automation, calls, events = make_automation(monkeypatch)
    automation.step(session("UTILITY", [(3, "AVAILABLE")]), now=0)

    calls.clear()
    swapped = session("MIDDLE", team={0: "MIDDLE", 3: "UTILITY"})
    automation.step(swapped, now=1)
    assert posts(calls) == []
    assert ("success", "Role swap accepted: now MID") in events


def test_step_accepts_a_better_offer_over_its_own_request(monkeypatch):
    automation, calls, events = make_automation(monkeypatch)
    automation.step(session("UTILITY", [(1, "AVAILABLE")]), now=0)
    assert posts(calls) == [["101", "request"]]

    calls.clear()
    automation.step(session("UTILITY", [(1, "SENT"), (3, "RECEIVED")]), now=1)
    assert posts(calls) == [["101", "cancel"], ["103", "accept"]]
    assert ("success", "Accepted role swap to MID") in events


def test_without_retry_it_asks_each_teammate_once_then_gives_up(monkeypatch):
    automation, calls, events = make_automation(monkeypatch, retry=False)
    automation._asked = {1, 3}
    automation._game_id = 1

    for now in range(60):
        automation.step(session("UTILITY", [(1, "AVAILABLE"), (3, "AVAILABLE")]), now=now)

    assert posts(calls) == []
    assert events.count(("warning", "No better role swap available")) == 1


def requests_over_time(automation, calls, answer_after, until=40):
    """Run the loop every 0.5s; each request is declined ``answer_after`` seconds later."""
    sent_at = {}
    asked = []
    now = 0.0
    while now <= until:
        states = []
        for cell in (1, 3):
            if cell in sent_at and now - sent_at[cell] < answer_after:
                states.append((cell, "SENT"))
            else:
                sent_at.pop(cell, None)
                states.append((cell, "AVAILABLE"))
        calls.clear()
        automation.step(session("UTILITY", states), now=now)
        for cell, verb in posts(calls):
            cell = int(cell) - 100
            if verb == "request":
                sent_at[cell] = now
                asked.append((now, cell))
            elif verb == "cancel":
                sent_at.pop(cell, None)
        now += 0.5
    return asked


@pytest.mark.parametrize("answer_after", [0.5, 3, 99])
@pytest.mark.parametrize("interval", [10, 20, 30])
def test_with_retry_each_teammate_is_asked_on_a_fixed_interval(monkeypatch, interval, answer_after):
    automation, calls, events = make_automation(monkeypatch, retry=interval)

    asked = requests_over_time(automation, calls, answer_after, until=60)

    # However fast they decline, MID is asked again exactly every interval.
    mid = [now for now, cell in asked if cell == 3]
    assert mid == [interval * round_ for round_ in range(60 // interval + 1)]
    # TOP is asked in the time left in each round, on the same interval.
    top = [now for now, cell in asked if cell == 1]
    assert top and all(later - earlier == interval for earlier, later in zip(top, top[1:]))
    assert not any(level == "warning" for level, _ in events)


@pytest.mark.parametrize("answer_after", [3, 7, 99])
def test_a_short_interval_cuts_slow_requests_but_keeps_its_rhythm(monkeypatch, answer_after):
    automation, calls, _events = make_automation(monkeypatch, retry=5)

    asked = requests_over_time(automation, calls, answer_after, until=41)

    # A request still open when the round ends is cancelled, and MID is asked
    # again as soon as the client frees it: at most one poll late, never drifting.
    mid = [now for now, cell in asked if cell == 3]
    for round_, asked_at in enumerate(mid):
        assert 5 * round_ <= asked_at <= 5 * round_ + role_swap_module.POLL_SECONDS
    assert len(mid) == 9


def test_with_retry_an_unanswered_request_keeps_the_same_interval(monkeypatch):
    automation, calls, _events = make_automation(monkeypatch, preferences=("MIDDLE",), retry=10)

    # Nobody ever answers: each request is cancelled after the timeout.
    asked = requests_over_time(automation, calls, answer_after=99, until=30)

    assert [now for now, _cell in asked] == [0, 10, 20, 30]


def test_a_refused_request_waits_for_the_interval(monkeypatch):
    automation, calls, _events = make_automation(monkeypatch, preferences=("MIDDLE",), retry=10)
    automation.rengar.lcu_request = lambda method, endpoint, body: (
        calls.append((method, endpoint)) or FakeResponse(status_code=400)
    )

    for now in range(0, 25):
        automation.step(session("UTILITY", [(3, "AVAILABLE")]), now=now)

    assert [verb for _cell, verb in posts(calls)] == ["request"] * 3


def test_a_request_sent_by_hand_does_not_stall_the_loop(monkeypatch):
    automation, calls, events = make_automation(monkeypatch)
    automation._game_id = 1
    stuck = session("UTILITY", [(1, "AVAILABLE"), (3, "SENT")])

    automation.step(stuck, now=0)
    automation.step(stuck, now=role_swap_module.REQUEST_TIMEOUT_SECONDS - 1)
    assert posts(calls) == []

    automation.step(stuck, now=role_swap_module.REQUEST_TIMEOUT_SECONDS)
    assert posts(calls) == [["103", "cancel"]]

    # MID is the better role, so it is asked as soon as the client frees it.
    automation.step(
        session("UTILITY", [(1, "AVAILABLE"), (3, "AVAILABLE")]),
        now=role_swap_module.REQUEST_TIMEOUT_SECONDS + 0.5,
    )
    assert posts(calls) == [["103", "cancel"], ["103", "request"]]
    assert not any("did not answer" in message for _level, message in events)


def test_a_new_game_forgets_who_was_asked(monkeypatch):
    automation, calls, _events = make_automation(monkeypatch)
    automation._asked = {3}
    automation._game_id = 1

    automation.step(session("UTILITY", [(3, "AVAILABLE")], game_id=2), now=1)
    assert posts(calls) == [["103", "request"]]


def test_monitor_does_nothing_outside_champ_select(monkeypatch):
    automation, _calls, _events = make_automation(monkeypatch)
    requests = []

    def lcu_request(method, endpoint, body):
        requests.append((method, endpoint))
        return FakeResponse(status_code=404, text='{"errorCode":"RPC_ERROR"}')

    def stop(_seconds):
        raise StopMonitor

    automation.rengar.lcu_request = lcu_request
    monkeypatch.setattr(role_swap_module.time, "sleep", stop)
    with pytest.raises(StopMonitor):
        automation.monitor_champ_select()
    assert requests == [("GET", "/lol-champ-select/v1/session")]


def test_configure_validates_and_enables(monkeypatch):
    automation, _calls, events = make_automation(monkeypatch, preferences=())
    assert not automation.enabled

    with pytest.raises(ValueError):
        automation.configure([])
    with pytest.raises(ValueError):
        automation.configure(["TOP", "TOP"])
    with pytest.raises(ValueError):
        automation.configure(["FILL"])
    with pytest.raises(ValueError):
        automation.configure(["TOP", "JUNGLE", "MIDDLE"])

    automation.set_retry_interval(15)
    automation.configure(["MIDDLE", "TOP"])
    assert automation.enabled
    assert automation.label == "MID > TOP"
    # Saving the roles keeps the retry delay set in Configuration.
    assert automation.config["auto_role_swap"] == {
        "enabled": True,
        "preferences": ["MIDDLE", "TOP"],
        "retry_interval_seconds": 15,
    }
    assert ("success", "Auto Role Swap configured: MID > TOP") in events

    automation.disable()
    assert not automation.enabled
    assert automation.config["auto_role_swap"]["enabled"] is False


def test_saved_config_keeps_only_primary_and_secondary(monkeypatch):
    automation, _calls, _events = make_automation(
        monkeypatch, preferences=("MIDDLE", "TOP", "JUNGLE", "MIDDLE", "FILL")
    )
    assert automation.preferences == ["MIDDLE", "TOP"]


def test_retry_interval_is_kept_between_5_and_30_seconds_or_off(monkeypatch):
    for saved, expected in ((0, 0), (None, 0), ("x", 0), (2, 5), (12, 12), (90, 30)):
        automation, _calls, _events = make_automation(monkeypatch, retry=saved)
        assert automation.retry_interval == expected


def test_old_on_off_setting_becomes_the_default_interval(monkeypatch):
    monkeypatch.setattr(role_swap_module, "save_config", lambda _config: None)
    config = {"auto_role_swap": {
        "enabled": True,
        "preferences": ["MIDDLE"],
        "retry_declined": True,
        "retry_interval_seconds": 0,  # added by the new defaults
    }}
    automation = AutoRoleSwap(config)
    assert automation.retry_interval == role_swap_module.DEFAULT_RETRY_INTERVAL

    automation.save_settings()
    assert "retry_declined" not in config["auto_role_swap"]


def test_enable_uses_the_saved_roles(monkeypatch):
    automation, _calls, events = make_automation(monkeypatch)
    automation.enabled = False

    automation.enable()

    assert automation.enabled
    assert automation.config["auto_role_swap"]["enabled"] is True
    assert ("info", "Auto Role Swap enabled: MID > TOP") in events

    automation.preferences = []
    automation.enabled = False
    with pytest.raises(ValueError):
        automation.enable()
    assert not automation.enabled
