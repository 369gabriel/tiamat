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
# With "keep asking" on, wait this long before asking everyone again.
RETRY_PAUSE_SECONDS = 5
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


def plan_step(session, preferences, declined):
    """Decide the next role-swap step for one champ-select session.

    Returns ``None`` when there is nothing to do right now, or one of
    ``("accept", swap, position)``, ``("waiting", swap, position)``,
    ``("request", swap, position)`` and ``("exhausted",)``.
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

    sent = next((swap for swap in swaps if swap.get("state") == "SENT"), None)
    if sent is not None:
        return "waiting", sent, positions[sent["cellId"]]

    candidates = [
        cell_id for cell_id, position in positions.items()
        if rank(position) < current_rank
    ]
    if not candidates:
        return None
    if all(cell_id in declined for cell_id in candidates):
        return ("exhausted",)

    available = sorted(
        (
            swap for swap in swaps
            if swap.get("state") == "AVAILABLE"
            and better(swap)
            and swap["cellId"] not in declined
        ),
        key=lambda swap: rank(positions[swap["cellId"]]),
    )
    if not available:
        return None
    swap = available[0]
    return "request", swap, positions[swap["cellId"]]


class AutoRoleSwap:
    def __init__(self, config=None, on_event=None):
        self.config = config if config is not None else load_config()
        settings = self.config.setdefault(
            "auto_role_swap",
            {"enabled": False, "preferences": [], "retry_declined": False},
        )
        preferences = settings.get("preferences") or []
        if not isinstance(preferences, list):
            preferences = []
        self.preferences = [
            position for position in dict.fromkeys(preferences) if position in POSITIONS
        ][:MAX_PREFERENCES]
        self.retry_declined = bool(settings.get("retry_declined"))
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
        settings["retry_declined"] = self.retry_declined
        save_config(self.config)

    def configure(self, preferences, retry_declined=False):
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
        self.retry_declined = bool(retry_declined)
        self.enabled = True
        self._reset_session()
        self.save_settings()
        self.on_event("success", f"Auto Role Swap configured: {self.label}")

    def disable(self):
        self.enabled = False
        self._reset_session()
        self.save_settings()
        self.on_event("info", "Auto Role Swap disabled")

    def _reset_session(self):
        self._game_id = None
        self._declined = set()
        self._pending = None
        self._exhausted_at = None
        self._gave_up = False

    def _post(self, swap_id, verb):
        return self.rengar.lcu_request("POST", f"{SWAPS_ENDPOINT}/{swap_id}/{verb}", "")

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
                self._post(pending["id"], "cancel")
                self._declined.add(pending["cell_id"])
                self._pending = None
                self.on_event("info", f"{label} did not answer the role swap")
        else:
            self._declined.add(pending["cell_id"])
            self._pending = None
            self.on_event("info", f"{label} declined the role swap")

    def step(self, session, now):
        """Run one role-swap step for the current champ-select session."""
        game_id = session.get("gameId")
        if game_id != self._game_id:
            self._reset_session()
            self._game_id = game_id

        if self._pending is not None:
            self._check_pending(session, now)

        plan = plan_step(session, self.preferences, self._declined)
        if plan is None:
            self._exhausted_at = None
            return
        action = plan[0]
        if action == "accept":
            _, swap, position = plan
            if self._pending is not None:
                # Our own request would block the better offer.
                self._post(self._pending["id"], "cancel")
                self._pending = None
            response = self._post(swap["id"], "accept")
            if not 200 <= response.status_code < 300:
                raise RuntimeError(
                    f"Could not accept role swap (HTTP {response.status_code})"
                )
            self.on_event("success", f"Accepted role swap to {short_position(position)}")
        elif action == "request":
            _, swap, position = plan
            response = self._post(swap["id"], "request")
            if 200 <= response.status_code < 300:
                self._pending = {
                    "id": swap["id"],
                    "cell_id": swap["cellId"],
                    "position": position,
                    "sent_at": now,
                }
                self.on_event("info", f"Asking {short_position(position)} to swap roles")
            else:
                # Move on to the next role instead of asking again at once.
                self._declined.add(swap["cellId"])
        elif action == "exhausted":
            if self.retry_declined:
                if self._exhausted_at is None:
                    self._exhausted_at = now
                elif now - self._exhausted_at >= RETRY_PAUSE_SECONDS:
                    self._declined.clear()
                    self._exhausted_at = None
            elif not self._gave_up:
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
