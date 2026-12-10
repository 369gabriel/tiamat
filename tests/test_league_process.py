import json

import psutil
import pytest

import LeagueProcess


class FakeProcess:
    def __init__(self, name, pid=1, exe=None, stubborn=False, denied=False):
        self.info = {"name": name, "exe": exe}
        self.pid = pid
        self.stubborn = stubborn
        self.denied = denied
        self.terminated = False
        self.killed = False

    def terminate(self):
        if self.denied:
            raise psutil.AccessDenied(self.pid)
        self.terminated = True

    def kill(self):
        if self.denied:
            raise psutil.AccessDenied(self.pid)
        self.killed = True

    def name(self):
        return self.info["name"]

    @property
    def running(self):
        if self.stubborn or self.denied:
            return True
        return not (self.terminated or self.killed)


def fake_wait_procs(processes, timeout=None):
    alive = [process for process in processes if process.running]
    gone = [process for process in processes if not process.running]
    return gone, alive


@pytest.fixture
def processes(monkeypatch):
    running = []
    monkeypatch.setattr(
        LeagueProcess.psutil, "process_iter", lambda attrs=None: list(running)
    )
    monkeypatch.setattr(LeagueProcess.psutil, "wait_procs", fake_wait_procs)
    return running


def test_find_league_processes_includes_the_riot_client_only_when_asked(processes):
    league = [
        FakeProcess("LeagueClient.exe", 1),
        FakeProcess("LeagueClientUx.exe", 2),
        FakeProcess("LeagueClientUxRender.exe", 3),
        FakeProcess("League of Legends.exe", 4),
    ]
    riot = [
        FakeProcess("RiotClientServices.exe", 5),
        FakeProcess("Riot Client.exe", 6),
    ]
    processes.extend(league + riot)
    processes.append(FakeProcess("vgc.exe", 7))
    processes.append(FakeProcess("explorer.exe", 8))
    processes.append(FakeProcess(None, 9))

    assert LeagueProcess.find_league_processes() == league
    assert LeagueProcess.find_league_processes(include_riot_client=True) == (
        league + riot
    )


def test_kill_league_returns_zero_when_nothing_runs(processes):
    assert LeagueProcess.kill_league() == 0


def test_kill_league_closes_league_and_the_riot_client(processes):
    client = FakeProcess("LeagueClient.exe", 1)
    game = FakeProcess("League of Legends.exe", 2)
    riot = FakeProcess("RiotClientServices.exe", 3)
    riot_ux = FakeProcess("Riot Client.exe", 4)
    vanguard = FakeProcess("vgc.exe", 5)
    processes.extend([client, game, riot, riot_ux, vanguard])

    assert LeagueProcess.kill_league() == 4
    assert all(p.terminated for p in (client, game, riot, riot_ux))
    assert not client.killed
    assert not vanguard.terminated


def test_kill_league_closes_a_riot_client_running_alone(processes):
    riot = FakeProcess("RiotClientServices.exe")
    processes.append(riot)

    assert LeagueProcess.kill_league() == 1
    assert riot.terminated


def test_kill_league_forces_processes_that_ignore_terminate(processes):
    frozen = FakeProcess("LeagueClientUx.exe", 1)
    frozen.terminate = lambda: None  # Ignores the polite request.
    processes.append(frozen)

    assert LeagueProcess.kill_league() == 1
    assert frozen.killed


def test_kill_league_reports_processes_it_cannot_close(processes):
    processes.append(FakeProcess("LeagueClient.exe", 1, denied=True))

    with pytest.raises(RuntimeError, match="LeagueClient.exe"):
        LeagueProcess.kill_league()


def test_find_riot_client_prefers_the_running_riot_client(processes, tmp_path):
    exe = tmp_path / "RiotClientServices.exe"
    exe.write_text("")
    processes.append(FakeProcess("RiotClientServices.exe", exe=str(exe)))

    assert LeagueProcess.find_riot_client() == exe


def test_find_riot_client_reads_the_install_file(processes, tmp_path, monkeypatch):
    exe = tmp_path / "Riot Client" / "RiotClientServices.exe"
    exe.parent.mkdir()
    exe.write_text("")
    installs = tmp_path / "RiotClientInstalls.json"
    installs.write_text(
        json.dumps({"rc_default": str(tmp_path / "missing.exe"), "rc_live": str(exe)})
    )
    monkeypatch.setattr(LeagueProcess, "RIOT_CLIENT_INSTALLS", installs)
    monkeypatch.setattr(LeagueProcess, "DEFAULT_RIOT_CLIENT_PATHS", ())

    assert LeagueProcess.find_riot_client() == exe


def test_find_riot_client_returns_none_when_not_installed(
    processes, tmp_path, monkeypatch
):
    monkeypatch.setattr(LeagueProcess, "RIOT_CLIENT_INSTALLS", tmp_path / "none.json")
    monkeypatch.setattr(LeagueProcess, "DEFAULT_RIOT_CLIENT_PATHS", ())

    assert LeagueProcess.find_riot_client() is None


@pytest.fixture
def launches(monkeypatch, tmp_path):
    exe = tmp_path / "RiotClientServices.exe"
    exe.write_text("")
    monkeypatch.setattr(LeagueProcess, "find_riot_client", lambda: exe)
    monkeypatch.setattr(LeagueProcess.time, "sleep", lambda _seconds: None)
    calls = []
    monkeypatch.setattr(
        LeagueProcess.subprocess,
        "Popen",
        lambda command, **kwargs: calls.append((command, kwargs)),
    )
    return exe, calls


def test_start_league_launches_league_through_the_riot_client(processes, launches):
    exe, calls = launches

    assert LeagueProcess.start_league() == 0
    command, kwargs = calls[0]
    assert command == [
        str(exe),
        "--launch-product=league_of_legends",
        "--launch-patchline=live",
    ]
    # Output must never reach the terminal Tiamat is drawing in.
    assert kwargs["stdout"] is LeagueProcess.subprocess.DEVNULL
    assert kwargs["stderr"] is LeagueProcess.subprocess.DEVNULL


def test_start_league_closes_league_and_the_riot_client_first(processes, launches):
    _exe, calls = launches
    client = FakeProcess("LeagueClient.exe")
    riot = FakeProcess("RiotClientServices.exe")
    processes.extend([client, riot])

    assert LeagueProcess.start_league() == 2
    assert client.terminated and riot.terminated
    assert len(calls) == 1


def test_start_league_does_not_close_league_when_it_cannot_relaunch(
    processes, monkeypatch
):
    client = FakeProcess("LeagueClient.exe")
    processes.append(client)
    monkeypatch.setattr(LeagueProcess, "find_riot_client", lambda: None)

    with pytest.raises(RuntimeError, match="Riot Client"):
        LeagueProcess.start_league()
    assert not client.terminated


def test_start_league_does_not_launch_when_league_will_not_close(
    processes, launches
):
    _exe, calls = launches
    processes.append(FakeProcess("LeagueClient.exe", denied=True))

    with pytest.raises(RuntimeError):
        LeagueProcess.start_league()
    assert calls == []
