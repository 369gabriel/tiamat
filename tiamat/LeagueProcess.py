"""Close and launch the League of Legends client from outside the LCU API.

These work without a client connection: the LCU cannot start a client that is
not running, and a frozen client may not answer its API at all.
"""

import json
import os
import subprocess
import time
from pathlib import Path

import psutil

# Everything that belongs to League itself.
LEAGUE_PROCESS_NAMES = frozenset(
    name.lower()
    for name in (
        "LeagueClient.exe",
        "LeagueClientUx.exe",
        "LeagueClientUxRender.exe",
        "League of Legends.exe",
        "LeagueCrashHandler.exe",
        "LeagueCrashHandler64.exe",
    )
)
RIOT_CLIENT_PROCESS_NAME = "riotclientservices.exe"
# The Riot Client closes along with League. Vanguard is left alone.
RIOT_CLIENT_PROCESS_NAMES = frozenset(
    name.lower()
    for name in (
        "RiotClientServices.exe",
        "Riot Client.exe",
        "RiotClientUx.exe",
        "RiotClientUxRender.exe",
        "RiotClientCrashHandler.exe",
    )
)
RIOT_CLIENT_INSTALLS = Path(
    os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
    "Riot Games",
    "RiotClientInstalls.json",
)
DEFAULT_RIOT_CLIENT_PATHS = (
    Path(r"C:\Riot Games\Riot Client\RiotClientServices.exe"),
)
LAUNCH_ARGUMENTS = ("--launch-product=league_of_legends", "--launch-patchline=live")
# Processes get this long to close before they are forced to.
TERMINATE_TIMEOUT_SECONDS = 5
KILL_TIMEOUT_SECONDS = 3


def find_league_processes(include_riot_client=False):
    names = LEAGUE_PROCESS_NAMES
    if include_riot_client:
        names = names | RIOT_CLIENT_PROCESS_NAMES
    processes = []
    for process in psutil.process_iter(["name"]):
        name = (process.info.get("name") or "").lower()
        if name in names:
            processes.append(process)
    return processes


def kill_league():
    """Close League and the Riot Client, and return how many processes ran.

    Raises ``RuntimeError`` if any of them is still running afterwards, which
    usually means Tiamat lacks the rights to end it.
    """
    processes = find_league_processes(include_riot_client=True)
    if not processes:
        return 0

    for process in processes:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
        except psutil.AccessDenied:
            # Left in the list: the forced kill below reports it if it stays.
            pass
    _gone, alive = psutil.wait_procs(processes, timeout=TERMINATE_TIMEOUT_SECONDS)

    for process in alive:
        try:
            process.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    _gone, alive = psutil.wait_procs(alive, timeout=KILL_TIMEOUT_SECONDS)

    if alive:
        names = sorted({_process_name(process) for process in alive})
        raise RuntimeError(f"Could not close {', '.join(names)}")
    return len(processes)


def _process_name(process):
    try:
        return process.name()
    except psutil.Error:
        return f"process {process.pid}"


def find_riot_client():
    """Return the path of RiotClientServices.exe, or ``None`` if not found."""
    # A running Riot Client is the most reliable answer.
    for process in psutil.process_iter(["name", "exe"]):
        if (process.info.get("name") or "").lower() == RIOT_CLIENT_PROCESS_NAME:
            exe = process.info.get("exe")
            if exe and Path(exe).is_file():
                return Path(exe)

    try:
        installs = json.loads(RIOT_CLIENT_INSTALLS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        installs = {}
    if isinstance(installs, dict):
        for key in ("rc_default", "rc_live", "rc_beta"):
            path = installs.get(key)
            if isinstance(path, str) and Path(path).is_file():
                return Path(path)

    for path in DEFAULT_RIOT_CLIENT_PATHS:
        if path.is_file():
            return path
    return None


def start_league():
    """Close League and the Riot Client if they run, then launch League.

    The Riot Client starts again with it. Returns how many processes were
    closed first.
    """
    riot_client = find_riot_client()
    if riot_client is None:
        raise RuntimeError("Could not find the Riot Client installation")

    closed = kill_league()
    if closed:
        # Give Windows a moment to release what the closed clients held.
        time.sleep(1)

    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        [str(riot_client), *LAUNCH_ARGUMENTS],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=creationflags,
    )
    return closed
