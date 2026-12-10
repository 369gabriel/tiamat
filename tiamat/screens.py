import re

from rich.console import Group
from rich.padding import Padding
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Select, Static, TextArea
from textual.widgets.option_list import Option
from textual.suggester import Suggester

from version import __version__
from widgets import FEATURES, INFO, MUTED, feature_controls


class EnterSelect(Select, inherit_bindings=False):
    BINDINGS = [Binding("enter", "show_overlay", "Show menu", show=False)]


class DelayStepper(Static, can_focus=True):
    BINDINGS = [
        Binding("left", "decrease", "Decrease", show=False),
        Binding("right", "increase", "Increase", show=False),
        Binding("home", "minimum", "Minimum", show=False),
        Binding("end", "maximum", "Maximum", show=False),
    ]
    value = reactive(0.0)

    def __init__(self, value, id):
        super().__init__(id=id, classes="delay-stepper")
        self.value = self.clamp(value)

    @staticmethod
    def clamp(value):
        return round(min(2.0, max(0.0, float(value))), 1)

    def validate_value(self, value):
        return self.clamp(value)

    def watch_value(self, value):
        self.update(f"<  {value:.1f}s  >")

    def action_decrease(self):
        self.value = self.clamp(self.value - 0.1)

    def action_increase(self):
        self.value = self.clamp(self.value + 0.1)

    def action_minimum(self):
        self.value = 0.0

    def action_maximum(self):
        self.value = 2.0

    def on_click(self, event):
        event.stop()
        self.focus()
        if event.x < self.size.width / 2:
            self.action_decrease()
        else:
            self.action_increase()


class ChoiceStepper(Static, can_focus=True):
    """Steps through a fixed list of ``(label, value)`` options with left/right."""

    BINDINGS = [
        Binding("left", "step(-1)", "Previous", show=False),
        Binding("right", "step(1)", "Next", show=False),
        Binding("home", "first", "First", show=False),
        Binding("end", "last", "Last", show=False),
    ]
    index = reactive(0)

    def __init__(self, options, value, id):
        super().__init__(id=id, classes="choice-stepper")
        self.options = list(options)
        values = [option_value for _label, option_value in self.options]
        self.index = values.index(value) if value in values else 0

    @property
    def value(self):
        return self.options[self.index][1]

    def validate_index(self, index):
        return min(len(self.options) - 1, max(0, index))

    def watch_index(self, index):
        self.update(f"<  {self.options[index][0]:^4}  >")

    def action_step(self, change):
        self.index += change

    def action_first(self):
        self.index = 0

    def action_last(self):
        self.index = len(self.options) - 1

    def on_click(self, event):
        event.stop()
        self.focus()
        self.action_step(-1 if event.x < self.size.width / 2 else 1)


class ToggleSwitch(Static, can_focus=True):
    BINDINGS = [
        Binding("enter", "toggle", "Toggle", show=False),
        Binding("space", "toggle", "Toggle", show=False),
        Binding("left", "set_off", "Off", show=False),
        Binding("right", "set_on", "On", show=False),
    ]
    value = reactive(True)

    def __init__(self, value, id):
        super().__init__(id=id, classes="toggle-switch")
        self.value = bool(value)

    def watch_value(self, value):
        self.update("<  ON  >" if value else "<  OFF >")

    def action_toggle(self):
        self.value = not self.value

    def action_set_on(self):
        self.value = True

    def action_set_off(self):
        self.value = False

    def on_click(self, event):
        event.stop()
        self.focus()
        self.action_toggle()


class DialogScreen(ModalScreen):
    def on_key(self, event):
        if event.key == "escape":
            event.stop()
            self.dismiss(None)
            return

        if event.key in {"left", "right"} and isinstance(self.focused, Button):
            buttons = list(self.query(".dialog-actions Button"))
            if len(buttons) < 2:
                return
            event.stop()
            index = buttons.index(self.focused)
            change = -1 if event.key == "left" else 1
            buttons[(index + change) % len(buttons)].focus()
            return

        if event.key == "up" and isinstance(self.focused, Button):
            fields = [
                field
                for field in self.query(
                    "Input, Select, TextArea, OptionList, DelayStepper, ToggleSwitch, ChoiceStepper"
                )
                if field.display and not field.disabled
            ]
            if fields:
                event.stop()
                fields[-1].focus()
            return

        focused = self.focused
        if event.key in {"down", "up"} and (
            isinstance(focused, Input)
            or isinstance(focused, DelayStepper)
            or isinstance(focused, ToggleSwitch)
            or isinstance(focused, ChoiceStepper)
            or (
                isinstance(focused, EnterSelect)
                and not focused.expanded
            )
        ):
            event.stop()
            if event.key == "down":
                self.focus_next()
            else:
                fields = [
                    field
                    for field in self.query(
                        "Input, Select, TextArea, OptionList, DelayStepper, ToggleSwitch, ChoiceStepper"
                    )
                    if field.display and not field.disabled
                ]
                if fields and focused is not fields[0]:
                    self.focus_previous()


def _normalize(text):
    return "".join(character for character in text.casefold() if character.isalnum())


def _is_subsequence(query, text):
    remaining = iter(text)
    return all(character in remaining for character in query)


# Common short names that no matching rule would find.
CHAMPION_ALIASES = {
    "j4": "Jarvan IV",
    "gp": "Gangplank",
    "ww": "Warwick",
    "lb": "LeBlanc",
}


def match_champion(query, names):
    """Return the champion name that best matches what was typed, or None.

    Punctuation and case are ignored, so "kaisa" finds Kai'Sa. A name that
    starts with the query wins over a word that does ("fortune"), then
    initials ("mf"), then any substring or letters in order ("asol").
    """
    typed = _normalize(query)
    if not typed:
        return None
    alias = CHAMPION_ALIASES.get(typed)
    if alias:
        found = next((name for name in names if _normalize(name) == _normalize(alias)), None)
        if found:
            return found
    best = None
    for name in names:
        normalized = _normalize(name)
        words = [word for word in map(_normalize, re.split(r"[\s'.&]+", name)) if word]
        initials = "".join(word[0] for word in words)
        if normalized == typed:
            rank = 0
        elif normalized.startswith(typed):
            rank = 1
        elif any(word.startswith(typed) for word in words):
            rank = 2
        elif len(words) > 1 and len(typed) > 1 and initials.startswith(typed):
            rank = 3
        elif typed in normalized:
            rank = 4
        elif _is_subsequence(typed, normalized):
            rank = 5
        else:
            continue
        candidate = (rank, len(normalized), name)
        if best is None or candidate < best:
            best = candidate
    return best[2] if best else None


class ChampionSuggester(Suggester):
    """Completes the typed text inline when the best match starts with it."""

    def __init__(self, names):
        super().__init__(use_cache=True, case_sensitive=False)
        self.names = names

    async def get_suggestion(self, value):
        match = match_champion(value, self.names)
        if match and match.casefold().startswith(value):
            return match
        return None


class ChampionScreen(DialogScreen):
    """Champion fields you type into; the best match is shown under each one.

    ``fields`` holds ``(key, label, names, value, optional)`` tuples. The
    dialog returns one champion name per field, or "" for an empty optional one.
    """

    def __init__(self, title, description, fields):
        super().__init__()
        self.dialog_title = title
        self.description = description
        self.fields = fields

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog form-dialog"):
            yield Label(self.dialog_title, classes="dialog-title")
            if self.description:
                yield Static(self.description, classes="dialog-copy")
            for key, label, names, value, optional in self.fields:
                yield Label(label, classes="field-label")
                yield Input(
                    value=value,
                    placeholder="None" if optional else "Type a champion name",
                    suggester=ChampionSuggester(names),
                    id=key,
                )
                yield Static("", id=f"{key}-match", classes="champion-match")
            yield Static("", id="form-error", classes="form-error")
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(
                    "Save",
                    id="submit",
                    variant="primary",
                    compact=True,
                )

    def on_mount(self):
        for key, *_rest in self.fields:
            self.show_match(key)
        self.query(Input).first().focus()

    def field(self, key):
        return next(field for field in self.fields if field[0] == key)

    def resolve(self, key):
        """``(name, problem)`` for what is typed in a field."""
        _key, label, names, _value, optional = self.field(key)
        typed = self.query_one(f"#{key}", Input).value.strip()
        if not typed:
            return "", "" if optional else f"{label} is required."
        match = match_champion(typed, names)
        if match is None:
            return None, f"No champion matches \"{typed}\"."
        return match, ""

    def show_match(self, key):
        match, problem = self.resolve(key)
        typed = self.query_one(f"#{key}", Input).value.strip()
        hint = self.query_one(f"#{key}-match", Static)
        hint.set_class(match is None, "no-match")
        if match is None:
            hint.update("No match")
        elif match and match.casefold() != typed.casefold():
            hint.update(match)
        else:
            hint.update("")

    def on_input_changed(self, event):
        if event.input.id:
            self.show_match(event.input.id)
            self.query_one("#form-error", Static).update("")

    def on_input_submitted(self, event):
        event.stop()
        inputs = list(self.query(Input))
        index = inputs.index(event.input)
        if index + 1 < len(inputs):
            inputs[index + 1].focus()
        else:
            self.submit()

    def validate(self, values):
        return ""

    def submit(self):
        values = []
        for key, *_rest in self.fields:
            match, problem = self.resolve(key)
            if problem:
                self.query_one("#form-error", Static).update(problem)
                self.query_one(f"#{key}", Input).focus()
                return
            values.append(match)
        values = tuple(values)
        error = self.validate(values)
        if error:
            self.query_one("#form-error", Static).update(error)
            return
        self.dismiss(values)

    def on_button_pressed(self, event):
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        self.submit()


class InstalockScreen(ChampionScreen):
    def __init__(self, champions, champion, fallback):
        super().__init__(
            "Instalock",
            "The fallback is locked only when your main champion is unavailable.",
            [
                ("main-champion", "Main champion", ["Random", *champions], champion, False),
                ("fallback-champion", "Fallback champion", list(champions), fallback or "", True),
            ],
        )

    def validate(self, values):
        champion, fallback = values
        if fallback and champion == fallback:
            return "Choose a different fallback champion."
        return ""


class AutoBanScreen(ChampionScreen):
    def __init__(self, champions, champion):
        if champion not in champions:
            champion = ""
        super().__init__(
            "AutoBan",
            "",
            [("autoban-champion", "Champion to ban", list(champions), champion, False)],
        )


class SettingsScreen(DialogScreen):
    PROVIDERS = (
        ("Porofessor", "porofessor"),
        ("OP.GG", "opgg"),
        ("U.GG", "ugg"),
    )
    DEFAULT_DELAYS = {
        "auto-accept-delay": 0.0,
        "instalock-delay": 0.3,
        "autoban-delay": 0.3,
    }

    DEFAULT_NOTIFICATIONS = {
        "notify-info": True,
        "notify-warning": True,
        "notify-error": True,
    }

    def __init__(
        self,
        provider,
        delays,
        notifications=None,
        check_updates=True,
        show_footer=True,
        role_swap_retry=0,
        role_swap_retry_options=(("OFF", 0),),
    ):
        super().__init__()
        self.provider = provider
        self.delays = delays
        self.role_swap_retry = role_swap_retry
        self.role_swap_retry_options = role_swap_retry_options
        self.check_updates = check_updates
        self.show_footer = show_footer
        self.notifications = notifications or dict(
            info=True, warning=True, error=True
        )

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog settings-dialog"):
            yield Label("Configuration", classes="dialog-title")
            yield Label("MULTI-SEARCH", classes="settings-section")
            with Horizontal(classes="setting-row provider-row"):
                yield Label("Website", classes="setting-name")
                yield EnterSelect(
                    self.PROVIDERS,
                    value=self.provider,
                    allow_blank=False,
                    id="reveal-provider",
                    classes="provider-select",
                )
            yield Label("AUTOMATION DELAYS", classes="settings-section")
            with Horizontal(classes="setting-row"):
                yield Label("Auto Accept", classes="setting-name")
                yield DelayStepper(
                    self.delays["auto_accept"], id="auto-accept-delay"
                )
            with Horizontal(classes="setting-row"):
                yield Label("Instalock", classes="setting-name")
                yield DelayStepper(
                    self.delays["instalock"], id="instalock-delay"
                )
            with Horizontal(classes="setting-row"):
                yield Label("AutoBan", classes="setting-name")
                yield DelayStepper(
                    self.delays["autoban"], id="autoban-delay"
                )
            yield Label("AUTO ROLE SWAP", classes="settings-section")
            with Horizontal(classes="setting-row"):
                yield Label("Ask again if declined", classes="setting-name")
                yield ChoiceStepper(
                    self.role_swap_retry_options,
                    self.role_swap_retry,
                    id="role-swap-retry",
                )
            yield Label("NOTIFICATIONS", classes="settings-section")
            with Horizontal(classes="setting-row"):
                yield Label("Info & success", classes="setting-name")
                yield ToggleSwitch(self.notifications["info"], id="notify-info")
            with Horizontal(classes="setting-row"):
                yield Label("Warnings", classes="setting-name")
                yield ToggleSwitch(
                    self.notifications["warning"], id="notify-warning"
                )
            with Horizontal(classes="setting-row"):
                yield Label("Errors", classes="setting-name")
                yield ToggleSwitch(self.notifications["error"], id="notify-error")
            yield Label("UPDATES", classes="settings-section")
            with Horizontal(classes="setting-row"):
                yield Label("Check on startup", classes="setting-name")
                yield ToggleSwitch(self.check_updates, id="check-updates")
            yield Label("INTERFACE", classes="settings-section")
            with Horizontal(classes="setting-row"):
                yield Label("Show footer", classes="setting-name")
                yield ToggleSwitch(self.show_footer, id="show-footer")
            with Horizontal(classes="dialog-actions"):
                yield Button("Reset", id="reset", compact=True)
                yield Button("Cancel", id="cancel", compact=True)
                yield Button("Save", id="submit", variant="primary", compact=True)

    def on_mount(self):
        self.query_one("#reveal-provider", Select).focus()

    def on_button_pressed(self, event):
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        if event.button.id == "reset":
            self.query_one("#reveal-provider", Select).value = "porofessor"
            for stepper_id, value in self.DEFAULT_DELAYS.items():
                self.query_one(f"#{stepper_id}", DelayStepper).value = value
            for toggle_id, value in self.DEFAULT_NOTIFICATIONS.items():
                self.query_one(f"#{toggle_id}", ToggleSwitch).value = value
            self.query_one("#check-updates", ToggleSwitch).value = True
            self.query_one("#show-footer", ToggleSwitch).value = True
            self.query_one("#role-swap-retry", ChoiceStepper).action_first()
            self.query_one("#reveal-provider", Select).focus()
            return
        self.dismiss(
            {
                "provider": self.query_one("#reveal-provider", Select).value,
                "auto_accept_delay": self.query_one(
                    "#auto-accept-delay", DelayStepper
                ).value,
                "instalock_delay": self.query_one(
                    "#instalock-delay", DelayStepper
                ).value,
                "autoban_delay": self.query_one(
                    "#autoban-delay", DelayStepper
                ).value,
                "notifications": {
                    level: self.query_one(f"#notify-{level}", ToggleSwitch).value
                    for level in ("info", "warning", "error")
                },
                "check_updates": self.query_one(
                    "#check-updates", ToggleSwitch
                ).value,
                "show_footer": self.query_one("#show-footer", ToggleSwitch).value,
                "role_swap_retry": self.query_one(
                    "#role-swap-retry", ChoiceStepper
                ).value,
            }
        )


class ConfirmScreen(DialogScreen):
    def __init__(self, title, message, confirm_label="Confirm"):
        super().__init__()
        self.dialog_title = title
        self.message = message
        self.confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog confirm-dialog"):
            yield Label(self.dialog_title, classes="dialog-title")
            yield Static(self.message, classes="dialog-copy")
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(
                    self.confirm_label,
                    id="confirm",
                    variant="error",
                    compact=True,
                )

    def on_mount(self):
        self.query_one("#cancel", Button).focus()

    def on_button_pressed(self, event):
        self.dismiss(event.button.id == "confirm")


class InputFormScreen(DialogScreen):
    def __init__(self, title, description, fields, submit_label="Save", validator=None):
        super().__init__()
        self.dialog_title = title
        self.description = description
        self.fields = fields
        self.submit_label = submit_label
        self.validator = validator

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog form-dialog"):
            yield Label(self.dialog_title, classes="dialog-title")
            if self.description:
                yield Static(self.description, classes="dialog-copy")
            for field in self.fields:
                key, label, placeholder, value = field[:4]
                max_length = field[4] if len(field) > 4 else 0
                yield Label(label, classes="field-label")
                yield Input(
                    value=value,
                    placeholder=placeholder,
                    id=f"field-{key}",
                    max_length=max_length,
                )
            yield Label("", id="form-error", classes="form-error")
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(
                    self.submit_label,
                    id="submit",
                    variant="primary",
                    compact=True,
                )

    def on_mount(self):
        self.query(Input).first().focus()

    def on_input_submitted(self, _event):
        self.submit()

    def on_button_pressed(self, event):
        if event.button.id == "cancel":
            self.dismiss(None)
        else:
            self.submit()

    def submit(self):
        values = {
            field[0]: self.query_one(f"#field-{field[0]}", Input).value
            for field in self.fields
        }
        if self.validator:
            error = self.validator(values)
            if error:
                self.query_one("#form-error", Label).update(error)
                return
        self.dismiss(values)


class RagequeueScreen(DialogScreen):
    def __init__(self, queue_options, position_options, values, positionless_queue_ids):
        super().__init__()
        self.queue_options = queue_options
        self.position_options = position_options
        self.values = values
        self.positionless_queue_ids = positionless_queue_ids

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog form-dialog"):
            yield Label("Ragequeue", classes="dialog-title")
            yield Static(
                "After each game, this lobby is created and matchmaking starts.",
                classes="dialog-copy",
            )
            yield Label("Queue", classes="field-label")
            yield EnterSelect(
                self.queue_options,
                value=self.values[0],
                allow_blank=False,
                id="queue",
                compact=True,
            )
            yield Label("First position", classes="field-label position-field")
            yield EnterSelect(
                self.position_options,
                value=self.values[1] or "TOP",
                allow_blank=False,
                id="first-position",
                classes="position-field",
                compact=True,
            )
            yield Label("Second position", classes="field-label position-field")
            yield EnterSelect(
                self.position_options,
                value=self.values[2] or "JUNGLE",
                allow_blank=False,
                id="second-position",
                classes="position-field",
                compact=True,
            )
            yield Label("", id="form-error", classes="form-error")
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(
                    "Save and enable",
                    id="submit",
                    variant="primary",
                    compact=True,
                )

    def on_mount(self):
        self.set_class(
            self.values[0] in self.positionless_queue_ids,
            "positionless-selected",
        )

    def on_select_changed(self, event):
        if event.select.id == "queue":
            self.set_class(
                event.value in self.positionless_queue_ids,
                "positionless-selected",
            )

    def on_button_pressed(self, event):
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        queue_id = self.query_one("#queue", Select).value
        first = self.query_one("#first-position", Select).value
        second = self.query_one("#second-position", Select).value
        if queue_id != 450 and first == second:
            self.query_one("#form-error", Label).update(
                "First and second positions must be different."
            )
            return
        self.dismiss((queue_id, first, second))


class AutoRoleSwapScreen(DialogScreen):
    SLOTS = ("Primary", "Secondary")

    def __init__(self, position_options, preferences):
        super().__init__()
        self.position_options = position_options
        self.preferences = list(preferences)

    def slot_value(self, index):
        if index < len(self.preferences):
            return self.preferences[index]
        return "MIDDLE" if index == 0 else Select.NULL

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog form-dialog"):
            yield Label("Auto Role Swap", classes="dialog-title")
            yield Static(
                "Asks teammates for better roles, best first.",
                classes="dialog-copy",
            )
            for row in range(0, len(self.SLOTS), 2):
                with Horizontal(classes="role-row"):
                    for index in (row, row + 1):
                        yield Label(self.SLOTS[index], classes="role-label")
                        yield EnterSelect(
                            self.position_options,
                            value=self.slot_value(index),
                            allow_blank=index > 0,
                            prompt="None",
                            id=f"role-{index + 1}",
                            classes="role-select",
                            compact=True,
                        )
            yield Label("", id="form-error", classes="form-error")
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(
                    "Save and enable",
                    id="submit",
                    variant="primary",
                    compact=True,
                )

    def on_button_pressed(self, event):
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        preferences = []
        for index in range(len(self.SLOTS)):
            value = self.query_one(f"#role-{index + 1}", Select).value
            if isinstance(value, str):
                preferences.append(value)
        if len(set(preferences)) != len(preferences):
            self.query_one("#form-error", Label).update(
                "Each role can be chosen only once."
            )
            return
        self.dismiss(preferences)


class BadgeScreen(DialogScreen):
    MODES = (
        ("Empty all badge slots", "empty"),
        ("Copy the first badge to all slots", "copy"),
        ("Set all slots to a glitched ID", "glitched"),
    )

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog form-dialog"):
            yield Label("Profile Badges", classes="dialog-title")
            yield Label("Mode", classes="field-label")
            yield EnterSelect(
                self.MODES,
                value="empty",
                allow_blank=False,
                id="badge-mode",
                compact=True,
            )
            yield Label("Glitched ID (0-5)", classes="field-label")
            yield Input("0", id="glitched-id")
            yield Label("", id="form-error", classes="form-error")
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(
                    "Apply badges",
                    id="submit",
                    variant="primary",
                    compact=True,
                )

    def on_button_pressed(self, event):
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        mode = self.query_one("#badge-mode", Select).value
        glitched_id = self.query_one("#glitched-id", Input).value
        if mode == "glitched":
            try:
                if not 0 <= int(glitched_id) <= 5:
                    raise ValueError
            except ValueError:
                self.query_one("#form-error", Label).update("Enter a number from 0 through 5.")
                return
        self.dismiss((mode, glitched_id))


class StatusScreen(DialogScreen):
    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog status-dialog"):
            yield Label("Status Message", classes="dialog-title")
            yield TextArea(
                placeholder="Shown to your friends",
                id="status-editor",
                compact=True,
            )
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(
                    "Save status",
                    id="submit",
                    variant="primary",
                    compact=True,
                )

    def on_mount(self):
        self.query_one(TextArea).focus()

    def on_button_pressed(self, event):
        if event.button.id == "cancel":
            self.dismiss(None)
        else:
            self.dismiss(self.query_one(TextArea).text)


class SearchScreen(DialogScreen):
    def __init__(self, title, description, choices, loading_message=""):
        super().__init__()
        self.dialog_title = title
        self.description = description
        self.choices = choices
        self.loading_message = loading_message

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog search-dialog"):
            yield Label(self.dialog_title, classes="dialog-title")
            yield Input(
                placeholder=self.description or "Type to filter",
                id="search-input",
            )
            yield Static(
                self.loading_message,
                id="search-status",
                classes="search-status",
            )
            yield OptionList(id="search-results", compact=True)
            with Horizontal(classes="dialog-actions"):
                yield Button("Cancel", id="cancel", compact=True)

    def on_mount(self):
        self.update_options("")
        self.query_one(Input).focus()

    def on_input_changed(self, event):
        self.update_options(event.value)

    def set_choices(self, choices):
        self.choices = choices
        self.query_one("#search-status", Static).update("")
        self.update_options(self.query_one(Input).value)

    def set_error(self, error):
        self.query_one("#search-status", Static).update(f"Could not load: {error}")

    def update_options(self, query):
        query = query.strip().lower()
        matches = [choice for choice in self.choices if query in choice[0].lower()][:200]
        options = [Option(label, id=f"value-{index}") for index, (label, _value) in enumerate(matches)]
        option_list = self.query_one(OptionList)
        option_list.clear_options()
        option_list.add_options(options)
        self.filtered_values = [value for _label, value in matches]
        option_list.highlighted = 0 if matches else None

    def on_input_submitted(self, _event):
        option_list = self.query_one(OptionList)
        highlighted = option_list.highlighted
        if highlighted is not None and highlighted < len(self.filtered_values):
            self.dismiss(self.filtered_values[highlighted])

    def on_key(self, event):
        if event.key in {"down", "up"} and self.query_one(Input).has_focus:
            option_list = self.query_one(OptionList)
            if option_list.option_count:
                current = option_list.highlighted or 0
                change = 1 if event.key == "down" else -1
                option_list.highlighted = max(
                    0, min(option_list.option_count - 1, current + change)
                )
            event.stop()
            return

    def on_option_list_option_selected(self, event):
        if event.option_index < len(self.filtered_values):
            self.dismiss(self.filtered_values[event.option_index])

    def on_button_pressed(self, _event):
        self.dismiss(None)


class HelpScreen(DialogScreen):
    KEYBOARD = (
        ("up / down  j / k", "navigate modules"),
        ("left / right  h / l", "switch columns, when there are two"),
        ("enter", "open the highlighted module"),
        ("space", "toggle the highlighted module"),
        ("c", "collapse or expand the current section"),
        ("enter / space on ▸", "expand a collapsed section"),
        ("click a section heading", "collapse or expand it"),
        ("number + enter", "open a module by number"),
        ("/", "filter modules"),
        ("?", "show this help"),
        ("u", "open the update page, when one is available"),
        ("q  or  99 + enter", "quit"),
        ("left / right click", "open / toggle a module"),
    )

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog help-dialog"):
            yield Label("Help", classes="dialog-title")
            with VerticalScroll(id="help-body", classes="help-body"):
                category = None
                for feature in FEATURES:
                    if feature.category != category:
                        category = feature.category
                        yield Static(category, classes="settings-section")
                    entry = Group(
                        Text(f"{feature.number:>2}  {feature.title}", style="bold"),
                        Padding(Text(feature.description, style=MUTED), (0, 0, 0, 4)),
                        Padding(Text(feature_controls(feature), style=INFO), (0, 0, 0, 4)),
                    )
                    yield Static(entry, classes="help-entry")
                yield Static("KEYBOARD", classes="settings-section")
                keys = Text()
                width = max(len(key) for key, _ in self.KEYBOARD)
                for index, (key, action) in enumerate(self.KEYBOARD):
                    if index:
                        keys.append("\n")
                    keys.append(f"  {key.ljust(width)}  ", style=INFO)
                    keys.append(action, style=MUTED)
                yield Static(keys, classes="help-entry")
                yield Static(f"tiamat v{__version__}", classes="dialog-copy")
            with Horizontal(classes="dialog-actions"):
                yield Button("Close", id="close", compact=True)

    def on_mount(self):
        self.query_one("#help-body", VerticalScroll).focus()

    def on_button_pressed(self, _event):
        self.dismiss(None)
