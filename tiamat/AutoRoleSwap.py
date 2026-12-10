import time

from ClientState import POSITION_LABELS
from Config import load_config, save_config
from RageQueue import RageQueue
from Rengar import Rengar

POSITIONS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
POSITION_NAMES = {
    position: name
    for name, position in RageQueue.POSITION_TYPES.values()
    if position in POSITIONS
}
# A primary and an optional secondary role, as in the lobby.
MAX_PREFERENCES = 2
POLL_SECONDS = 0.5
# A request nobody answers is cancelled so the next role can be asked.
REQUEST_TIMEOUT_SECONDS = 8
# With "ask again" on, a new round of requests starts every retry interval,
# however quickly teammates answered: the best role first, the next one with
# the time left in the round. 0 means each teammate is asked only once.
DEFAULT_RETRY_INTERVAL = 10
MIN_RETRY_INTERVAL = 5
MAX_RETRY_INTERVAL = 30


def normalize_retry_interval(value):
    """Whole seconds from 5 to 30, or 0 for off."""
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return 0
    if seconds <= 0:
        return 0
    return min(MAX_RETRY_INTERVAL, max(MIN_RETRY_INTERVAL, seconds))
SWAPS_ENDPOINT = "/lol-champ-select/v1/session/position-swaps"


def short_position(position):
    return POSITION_LABELS.get(position, position)


def _local_position(session):
    cell_id = session.get("localPlayerCellId")
    for player in session.get("myTeam", []):
        if player.get("cellId") == cell_id:
            return (player.get("assignedPosition") or "").upper()
    return ""


def _teammate_positions(session):
    cell_id = session.get("localPlayerCellId")
    return {
        player.get("cellId"): (player.get("assignedPosition") or "").upper()
        for player in session.get("myTeam", [])
        if player.get("cellId") != cell_id and player.get("assignedPosition")
    }


def plan_step(session, preferences, blocked, cancelled=frozenset()):
    """Decide the next role-swap step for one champ-select session.

    ``blocked`` holds the cells that must not be asked right now, and
    ``cancelled`` the swaps we cancelled that the client may still show as
    sent. Returns
    ``None`` when there is nothing to do, or one of ``("accept", swap, position)``,
    ``("waiting", swap, position)``, ``("request", swap, position)`` and
    ``("exhausted",)``, when every better role is blocked.
    """
    if not preferences:
        return None
    current = _local_position(session)
    if not current:
        return None

    def rank(position):
        return preferences.index(position) if position in preferences else len(preferences)

    current_rank = rank(current)
    if current_rank == 0:
        return None

    positions = _teammate_positions(session)
    swaps = [
        swap for swap in session.get("positionSwaps") or []
        if swap.get("cellId") in positions
    ]

    def better(swap):
        return rank(positions[swap["cellId"]]) < current_rank

    received = sorted(
        (swap for swap in swaps if swap.get("state") == "RECEIVED" and better(swap)),
        key=lambda swap: rank(positions[swap["cellId"]]),
    )
    if received:
        swap = received[0]
        return "accept", swap, positions[swap["cellId"]]

    sent = next(
        (
            swap for swap in swaps
            if swap.get("state") == "SENT" and swap.get("id") not in cancelled
        ),
        None,
    )
    if sent is not None:
        return "waiting", sent, positions[sent["cellId"]]

    candidates = [
        cell_id for cell_id, position in positions.items()
        if rank(position) < current_rank
    ]
    if not candidates:
        return None
    if all(cell_id in blocked for cell_id in candidates):
        return ("exhausted",)

    askable = sorted(
        (swap for swap in swaps if better(swap) and swap["cellId"] not in blocked),
        key=lambda swap: rank(positions[swap["cellId"]]),
    )
    for swap in askable:
        if swap.get("state") == "AVAILABLE":
            return "request", swap, positions[swap["cellId"]]
        if swap.get("id") in cancelled:
            # Our cancel has not reached the client yet: wait for this better
            # role to free up instead of asking a worse one.
            return None
    return None


class AutoRoleSwap:
    def __init__(self, config=None, on_event=None):
        self.config = config if config is not None else load_config()
        settings = self.config.setdefault(
            "auto_role_swap",
            {"enabled": False, "preferences": [], "retry_interval_seconds": 0},
        )
        preferences = settings.get("preferences") or []
        if not isinstance(preferences, list):
            preferences = []
        self.preferences = [
            position for position in dict.fromkeys(preferences) if position in POSITIONS
        ][:MAX_PREFERENCES]
        # Older versions only stored an on/off "retry_declined" switch.
        self.retry_interval = normalize_retry_interval(
            settings.get("retry_interval_seconds")
            or (DEFAULT_RETRY_INTERVAL if settings.get("retry_declined") else 0)
        )
        self.enabled = bool(settings.get("enabled")) and bool(self.preferences)
        self.rengar = Rengar()
        self.on_event = on_event or (lambda _level, _message: None)
        self._running = True
        self._reset_session()

    @property
    def label(self):
        return " > ".join(short_position(position) for position in self.preferences)

    def save_settings(self):
        settings = self.config.setdefault("auto_role_swap", {})
        settings["enabled"] = self.enabled
        settings["preferences"] = list(self.preferences)
        settings["retry_interval_seconds"] = self.retry_interval
        settings.pop("retry_declined", None)
        save_config(self.config)

    def configure(self, preferences):
        chosen = [position for position in preferences if position]
        if not chosen:
            raise ValueError("Choose at least one role")
        if len(chosen) > MAX_PREFERENCES:
            raise ValueError(f"Choose at most {MAX_PREFERENCES} roles")
        if any(position not in POSITIONS for position in chosen):
            raise ValueError("Unsupported role")
        if len(set(chosen)) != len(chosen):
            raise ValueError("Each role can be chosen only once")
        self.preferences = chosen
        self.enabled = True
        self._reset_session()
        self.save_settings()
        self.on_event("success", f"Auto Role Swap configured: {self.label}")

    def set_retry_interval(self, seconds):
        """Set the retry delay; the caller saves the shared config."""
        self.retry_interval = normalize_retry_interval(seconds)
        settings = self.config.setdefault("auto_role_swap", {})
        settings["retry_interval_seconds"] = self.retry_interval
        settings.pop("retry_declined", None)

    def enable(self):
        """Turn on with the saved roles."""
        if not self.preferences:
            raise ValueError("Choose at least one role")
        self.enabled = True
        self._reset_session()
        self.save_settings()
        self.on_event("info", f"Auto Role Swap enabled: {self.label}")

    def disable(self):
        self.enabled = False
        self._reset_session()
        self.save_settings()
        self.on_event("info", "Auto Role Swap disabled")

    def _reset_session(self):
        self._game_id = None
        self._round_started = None  # when the current round of requests began
        self._asked = set()  # cells asked in the current round
        self._cancelled = set()  # swap ids we cancelled, until the client agrees
        self._pending = None
        self._gave_up = False

    def _post(self, swap_id, verb):
        return self.rengar.lcu_request("POST", f"{SWAPS_ENDPOINT}/{swap_id}/{verb}", "")

    def _cancel_pending(self):
        self._post(self._pending["id"], "cancel")
        self._cancelled.add(self._pending["id"])
        self._pending = None

    def _check_pending(self, session, now):
        pending = self._pending
        swap = next(
            (
                swap for swap in session.get("positionSwaps") or []
                if swap.get("id") == pending["id"]
            ),
            None,
        )
        state = swap.get("state") if swap else None
        label = short_position(pending["position"])
        if _local_position(session) == pending["position"] or state == "ACCEPTED":
            self._pending = None
            self.on_event("success", f"Role swap accepted: now {label}")
        elif state == "SENT":
            if now - pending["sent_at"] >= REQUEST_TIMEOUT_SECONDS:
                self._cancel_pending()
                if pending["ours"]:
                    self.on_event("info", f"{label} did not answer the role swap")
        else:
            self._pending = None
            if pending["ours"]:
                self.on_event("info", f"{label} declined the role swap")

    def _start_round_if_due(self, now):
        """With "ask again" on, start over with the best role every interval."""
        if (
            not self.retry_interval
            or self._round_started is None
            or now - self._round_started < self.retry_interval
        ):
            return
        if self._pending is not None and self._pending["ours"]:
            # A request from the last round would block the best role.
            self._cancel_pending()
        # Keep the rounds on a fixed schedule, so the timing never drifts.
        elapsed = now - self._round_started
        self._round_started += elapsed - elapsed % self.retry_interval
        self._asked = set()

    def step(self, session, now):
        """Run one role-swap step for the current champ-select session."""
        game_id = session.get("gameId")
        if game_id != self._game_id:
            self._reset_session()
            self._game_id = game_id

        still_sent = {
            swap.get("id") for swap in session.get("positionSwaps") or []
            if swap.get("state") == "SENT"
        }
        self._cancelled &= still_sent

        if self._pending is not None:
            self._check_pending(session, now)
        self._start_round_if_due(now)

        plan = plan_step(session, self.preferences, self._asked, self._cancelled)
        if plan is None:
            return
        action = plan[0]
        if action == "accept":
            _, swap, position = plan
            if self._pending is not None:
                # Our own request would block the better offer.
                self._cancel_pending()
            response = self._post(swap["id"], "accept")
            if not 200 <= response.status_code < 300:
                raise RuntimeError(
                    f"Could not accept role swap (HTTP {response.status_code})"
                )
            self.on_event("success", f"Accepted role swap to {short_position(position)}")
        elif action == "waiting":
            _, swap, position = plan
            if self._pending is None:
                # A request sent by hand: give it the same timeout, so it
                # never stalls the loop.
                self._pending = {
                    "id": swap["id"],
                    "cell_id": swap["cellId"],
                    "position": position,
                    "sent_at": now,
                    "ours": False,
                }
        elif action == "request":
            _, swap, position = plan
            if self._round_started is None:
                self._round_started = now  # the first request starts the schedule
            # A refused request counts as asked, like a declined one.
            self._asked.add(swap["cellId"])
            self._cancelled.discard(swap["id"])
            response = self._post(swap["id"], "request")
            if 200 <= response.status_code < 300:
                self._pending = {
                    "id": swap["id"],
                    "cell_id": swap["cellId"],
                    "position": position,
                    "sent_at": now,
                    "ours": True,
                }
                self.on_event("info", f"Asking {short_position(position)} to swap roles")
        elif action == "exhausted" and not self.retry_interval and not self._gave_up:
            self._gave_up = True
            self.on_event("warning", "No better role swap available")

    def monitor_champ_select(self):
        while self._running:
            try:
                if not self.enabled:
                    self._reset_session()
                    time.sleep(POLL_SECONDS)
                    continue
                response = self.rengar.lcu_request(
                    "GET", "/lol-champ-select/v1/session", ""
                )
                if response.status_code != 200 or "RPC_ERROR" in response.text:
                    self._reset_session()
                else:
                    self.step(response.json(), time.monotonic())
                time.sleep(POLL_SECONDS)
            except Exception as error:
                self.on_event("error", f"Auto Role Swap: {error}")
                time.sleep(1)

    def stop(self):
        self._running = False
