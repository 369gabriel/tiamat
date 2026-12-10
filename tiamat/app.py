import threading
import time
import webbrowser

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Label, ListView, Static

from AutoAccept import AutoAccept
from AutoRoleSwap import (
    MAX_RETRY_INTERVAL,
    MIN_RETRY_INTERVAL,
    POSITION_NAMES,
    AutoRoleSwap,
)
from Backgrounds import change_profile_background, fetch_all_champion_skins
from Badges import change_profile_badges
from ClientState import DISCONNECTED, ClientSnapshot, ClientStateMonitor
from Config import get_automation_delay, load_config, save_config
from disconnect_reconnect_chat import Chat
from Icons import change_profile_icon
from Iconsclient import icon_client
from InstalockAutoban import InstalockAutoban
from LeagueProcess import find_league_processes, kill_league, start_league
from RageQueue import RageQueue
from RemoveFriends import get_friends, remove_all_friends
from Rengar import Rengar, find_league_client_credentials
from RestartUX import restart
from Reveal import REVEAL_PROVIDERS, build_profile_url, reveal
from Riotidchanger import change_riotid
from screens import (
    AutoBanScreen,
    AutoRoleSwapScreen,
    BadgeScreen,
    ConfirmScreen,
    HelpScreen,
    InputFormScreen,
    InstalockScreen,
    RagequeueScreen,
    SearchScreen,
    SettingsScreen,
    StatusScreen,
)
from StatusChanger import change_status
from Updater import check_for_update
from version import __version__
from widgets import (
    CATEGORIES,
    COMPACT_WIDTH,
    FEATURES,
    MAX_FEATURE_NUMBER,
    OFFLINE_FEATURES,
    CategoryItem,
    FeatureItem,
    FeatureList,
    LivePanel,
    menu_layout,
)


CONNECTION_POLL_SECONDS = 2
# Actions that finish sooner than this report only their result.
PROGRESS_NOTICE_SECONDS = 1.0


class TiamatApp(App):
    CSS_PATH = "tiamat.tcss"
    TITLE = "tiamat"
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, connect_on_mount=True, check_updates_on_mount=None):
        super().__init__()
        self.connect_on_mount = connect_on_mount
        self.check_updates_on_mount = (
            connect_on_mount
            if check_updates_on_mount is None
            else check_updates_on_mount
        )
        self.update_url = None
        self.config = load_config()
        self.connected = False
        self.account_text = "League Client not detected"
        self.chat = None
        self.shortcut_buffer = ""
        self.selected_feature_number = 1
        self._stopping = False
        self._monitors_started = False
        self._last_events = {}
        self._ui_thread_id = None
        self._mouse_toggle_number = None
        self.auto_accept = AutoAccept(self.config, self.receive_automation_event)
        self.champion_automation = InstalockAutoban(
            self.config, self.receive_automation_event
        )
        self.ragequeue = RageQueue(self.config, self.receive_automation_event)
        self.role_swap = AutoRoleSwap(self.config, self.receive_automation_event)
        self.client_snapshot = DISCONNECTED
        self.client_state = ClientStateMonitor(self.receive_client_snapshot)

    def compose(self) -> ComposeResult:
        with Horizontal(id="header"):
            yield Static(f"v{__version__}", id="version")
            yield Static(self.account_text, id="connection")

        collapsed = self.collapsed_sections()
        feature_items = []
        category = None
        for feature in FEATURES:
            if feature.category != category:
                category = feature.category
                feature_items.append(CategoryItem(category, category in collapsed))
            feature_items.append(FeatureItem(feature, category in collapsed))
        # Start on the first module, or on its heading if that is collapsed.
        initial_index = 0 if CATEGORIES[0] in collapsed else 1

        with Horizontal(id="workspace"):
            with Vertical(id="module-panel"):
                yield FeatureList(
                    *feature_items, initial_index=initial_index, id="feature-list"
                )
            with Vertical(id="detail-panel"):
                yield LivePanel(id="live-panel")

        yield Static("", id="shortcut-bar")
        yield Static(
            "arrows navigate   enter open   space toggle   / filter   ? help   q quit\n"
            "left click open   right click toggle   c collapse section",
            id="keybar",
        )

    def on_mount(self):
        self._ui_thread_id = threading.get_ident()
        self.update_layout(self.size)
        self.refresh_feature_states()
        self.show_feature(1)
        if self.connect_on_mount:
            self.run_worker(
                self.connection_loop,
                name="client-connection",
                group="connection",
                thread=True,
                exit_on_error=False,
            )
        if self.check_updates_on_mount and self.config.get("updates", {}).get(
            "check_on_startup", True
        ):
            self.run_worker(
                self.update_check,
                name="update-check",
                group="updates",
                thread=True,
                exit_on_error=False,
            )

    def update_check(self):
        update = check_for_update()
        if update is None or self._stopping:
            return
        try:
            self.call_from_thread(self.update_available, *update)
        except RuntimeError:
            return

    def update_available(self, latest_version, url):
        self.update_url = url
        self.query_one("#version", Static).update(
            f"v{__version__} -> v{latest_version}  [U] update"
        )
        self.query_one("#version", Static).set_class(True, "update-available")
        self.notify(
            f"Tiamat v{latest_version} is available (you have v{__version__}). "
            "Press U to open the download page.",
            title="Update available",
            timeout=15,
        )

    def open_update_page(self):
        if self.update_url:
            webbrowser.open(self.update_url)

    def on_resize(self, event):
        self.update_layout(event.size)

    def footer_enabled(self):
        return bool(self.config.get("interface", {}).get("show_footer", True))

    def collapsed_sections(self):
        saved = self.config.get("interface", {}).get("collapsed_sections", [])
        if not isinstance(saved, list):
            return []
        return [category for category in CATEGORIES if category in saved]

    def set_section_collapsed(self, category, collapsed):
        feature_list = self.query_one("#feature-list", FeatureList)
        if feature_list.is_collapsed(category) == collapsed:
            return
        feature_list.set_collapsed(category, collapsed)
        self.config.setdefault("interface", {})["collapsed_sections"] = [
            name for name in CATEGORIES if feature_list.is_collapsed(name)
        ]
        save_config(self.config)

    def toggle_section(self, category):
        feature_list = self.query_one("#feature-list", FeatureList)
        self.set_section_collapsed(category, not feature_list.is_collapsed(category))

    def on_category_item_toggle_requested(self, message):
        self.toggle_section(message.category)

    def update_layout(self, size):
        self.set_class(size.width <= COMPACT_WIDTH, "compact")
        show_footer = self.footer_enabled()
        self.set_class(not show_footer, "no-footer")
        two_columns, spaced = menu_layout(size.width, size.height, show_footer)
        # Two columns take the full width, so the live panel is hidden.
        self.set_class(two_columns, "wide-menu")
        for feature_list in self.query(FeatureList):
            feature_list.set_menu_layout(two_columns, spaced)

    def on_unmount(self):
        self._stopping = True
        self.auto_accept.stop()
        self.champion_automation.stop()
        self.ragequeue.stop()
        self.role_swap.stop()
        self.client_state.stop()

    def connection_loop(self):
        previous_credentials = (None, None)
        api = None
        account_text = None
        chat = None
        while not self._stopping:
            port, token = find_league_client_credentials()
            credentials = (port, token) if port and token else (None, None)
            if credentials != (None, None) and credentials != previous_credentials:
                try:
                    api = Rengar()
                    account_text = self.read_account_text(api)
                    try:
                        chat = Chat(api)
                    except Exception as error:
                        chat = None
                        self.call_from_thread(
                            self.add_activity,
                            "warning",
                            f"Chat status unavailable: {error}",
                        )
                    self.call_from_thread(
                        self.client_connected,
                        account_text or "League Client connected",
                        chat,
                        api,
                    )
                except Exception as error:
                    self.call_from_thread(
                        self.add_activity, "error", f"Client connection: {error}"
                    )
                    credentials = (None, None)
            elif previous_credentials != (None, None) and credentials == (None, None):
                self.call_from_thread(self.client_disconnected)
            elif credentials != (None, None):
                # The client accepts connections before the account and chat are
                # ready, so keep asking for whichever one is still missing.
                if account_text is None:
                    try:
                        account_text = self.read_account_text(api)
                    except Exception:
                        account_text = None
                    if account_text is not None:
                        self.call_from_thread(self.show_account, account_text)
                if chat is None:
                    try:
                        chat = Chat(api)
                    except Exception:
                        # Already reported when the client connected.
                        chat = None
                    if chat is not None:
                        self.call_from_thread(self.chat_available, chat)
            previous_credentials = credentials
            time.sleep(CONNECTION_POLL_SECONDS)

    @staticmethod
    def read_account_text(api):
        """Return the account line, or ``None`` while nobody is signed in yet."""
        summoner_response = api.lcu_request(
            "GET", "/lol-summoner/v1/current-summoner", ""
        )
        if summoner_response.status_code != 200:
            return None
        summoner = summoner_response.json()
        if not summoner.get("gameName"):
            return None
        region_response = api.lcu_request("GET", "/riotclient/region-locale", "")
        riot_id = f"{summoner['gameName']}#{summoner.get('tagLine', 'Unknown')}"
        region = ""
        if region_response.status_code == 200:
            region = region_response.json().get("webRegion", "").upper()
        return riot_id + (f"  {region}" if region else "")

    def show_account(self, account_text):
        self.account_text = account_text
        self.query_one("#connection", Static).update(account_text)

    def chat_available(self, chat):
        self.chat = chat
        self.refresh_feature_states()

    def client_connected(self, account_text, chat, api):
        self.connected = True
        self.chat = chat
        self.auto_accept.rengar = api
        self.champion_automation.rengar = api
        self.ragequeue.rengar = api
        self.role_swap.rengar = api
        self.client_state.attach(api)
        self.client_snapshot = ClientSnapshot(connected=True)
        self.show_account(account_text)
        self.query_one("#connection", Static).set_class(True, "connected")
        self.add_activity("system", "Connected to League Client")
        self.refresh_feature_states()
        if not self._monitors_started:
            self._monitors_started = True
            self.run_worker(
                self.auto_accept.monitor_queue,
                name="auto-accept-monitor",
                group="monitors",
                thread=True,
                exit_on_error=False,
            )
            self.run_worker(
                self.champion_automation.monitor_champ_select,
                name="champion-select-monitor",
                group="monitors",
                thread=True,
                exit_on_error=False,
            )
            self.run_worker(
                self.ragequeue.monitor_gameflow,
                name="ragequeue-monitor",
                group="monitors",
                thread=True,
                exit_on_error=False,
            )
            self.run_worker(
                self.role_swap.monitor_champ_select,
                name="role-swap-monitor",
                group="monitors",
                thread=True,
                exit_on_error=False,
            )
            self.run_worker(
                self.client_state.monitor,
                name="client-state-monitor",
                group="monitors",
                thread=True,
                exit_on_error=False,
            )

    def client_disconnected(self):
        self.connected = False
        self.chat = None
        self.account_text = "League Client not detected"
        connection = self.query_one("#connection", Static)
        connection.update(self.account_text)
        connection.set_class(False, "connected")
        self.client_state.attach(None)
        self.client_snapshot = DISCONNECTED
        self.add_activity("warning", "League Client disconnected; waiting to reconnect")
        self.refresh_feature_states()

    def receive_client_snapshot(self, snapshot):
        if self._stopping or not self.is_mounted:
            return
        if threading.get_ident() == self._ui_thread_id:
            self.apply_client_snapshot(snapshot)
            return
        try:
            self.call_from_thread(self.apply_client_snapshot, snapshot)
        except RuntimeError:
            return

    def apply_client_snapshot(self, snapshot):
        # A poll that was in flight when the client closed must not win.
        if snapshot.connected and not self.connected:
            return
        self.client_snapshot = snapshot
        self.render_live_panel()

    def receive_automation_event(self, level, message):
        if self._stopping or not self.is_mounted:
            return
        if threading.get_ident() == self._ui_thread_id:
            self.add_activity(level, message)
            return
        try:
            self.call_from_thread(self.add_activity, level, message)
        except RuntimeError:
            return

    def add_activity(self, level, message):
        category = level if level in {"error", "warning"} else "info"
        if not self.config.get("notifications", {}).get(category, True):
            return
        now = time.monotonic()
        event_key = (level, message)
        if now - self._last_events.get(event_key, -float("inf")) < (15 if level == "error" else 3):
            return
        self._last_events[event_key] = now
        severity = level if level in {"error", "warning"} else "information"
        self.notify(str(message), severity=severity)

    def feature_state(self, number):
        """The module's non-default state, or "" when there is nothing to report."""
        if number == 1:
            return "ON" if self.auto_accept.auto_accept_enabled else ""
        if number == 2:
            if not self.champion_automation.instalock_enabled:
                return ""
            return self.champion_automation.instalock_champion
        if number == 3:
            if not self.champion_automation.auto_ban_enabled:
                return ""
            return self.champion_automation.auto_ban_champion
        if number == 4:
            return self.ragequeue.queue_name if self.ragequeue.enabled else ""
        if number == 5:
            return self.role_swap.label if self.role_swap.enabled else ""
        if number == 12:
            return self.reveal_provider_name()
        if number == 16:
            state = self.chat.return_state() if self.chat else ""
            return "OFFLINE" if state == "OFFLINE" else ""
        return ""

    def reveal_provider_name(self):
        provider = self.config.get("lobby_reveal", {}).get("provider", "porofessor")
        return REVEAL_PROVIDERS.get(provider, "Porofessor")

    def live_automations(self):
        automation = self.champion_automation
        instalock = self.feature_state(2)
        if automation.instalock_enabled and automation.fallback_champion:
            instalock += f"  (fallback {automation.fallback_champion})"
        return (
            ("Auto Accept", self.feature_state(1)),
            ("Instalock", instalock),
            ("AutoBan", self.feature_state(3)),
            ("Ragequeue", self.feature_state(4)),
            ("Auto Role Swap", self.role_swap_summary()),
        )

    def role_swap_summary(self):
        summary = self.feature_state(5)
        if summary and self.role_swap.retry_interval:
            summary += f"  (asks again every {self.role_swap.retry_interval}s)"
        return summary

    def render_live_panel(self):
        if not self.is_mounted:
            return
        self.query_one("#live-panel", LivePanel).set_state(
            self.client_snapshot,
            self.live_automations(),
        )

    def refresh_feature_states(self):
        if not self.is_mounted:
            return
        for feature in FEATURES:
            state = self.feature_state(feature.number)
            label = self.query_one(f"#state-{feature.number}", Label)
            label.update(state)
            # Multi-Search shows a setting, not something that is switched on.
            label.set_class(bool(state) and feature.number != 12, "state-active")
        self.render_live_panel()

    def show_feature(self, number):
        self.selected_feature_number = number

    def on_list_view_highlighted(self, event):
        if isinstance(event.item, FeatureItem):
            self.show_feature(event.item.feature.number)

    def on_list_view_selected(self, event):
        if isinstance(event.item, FeatureItem):
            number = event.item.feature.number
            if self._mouse_toggle_number == number:
                self._mouse_toggle_number = None
                return
            self.activate_feature(number)
        elif isinstance(event.item, CategoryItem):
            self.toggle_section(event.item.category)

    def on_feature_item_toggle_requested(self, message):
        self._mouse_toggle_number = message.feature_number
        self.set_timer(0.25, self.clear_mouse_toggle_suppression)
        self.select_feature(message.feature_number)
        self.toggle_feature(message.feature_number)

    def clear_mouse_toggle_suppression(self):
        self._mouse_toggle_number = None

    def on_key(self, event):
        if len(self.screen_stack) > 1:
            return

        key = event.key
        if key.isdigit() and len(key) == 1:
            event.stop()
            self.append_shortcut(key)
            return
        if key == "escape" and self.shortcut_buffer:
            event.stop()
            self.clear_shortcut()
            return
        if key == "enter" and self.shortcut_buffer:
            event.stop()
            number = int(self.shortcut_buffer)
            self.clear_shortcut()
            if 1 <= number <= MAX_FEATURE_NUMBER:
                # Opening a module by number leaves collapsed sections alone.
                self.select_feature(number, reveal=False)
                self.activate_feature(number)
            elif number == 99:
                self.exit()
            return
        if key == "space":
            event.stop()
            highlighted = self.query_one(FeatureList).highlighted_child
            if isinstance(highlighted, CategoryItem):
                # Never toggle a module that is hidden in a collapsed section.
                self.toggle_section(highlighted.category)
            else:
                self.toggle_feature(self.selected_feature_number)
        elif key == "c":
            event.stop()
            highlighted = self.query_one(FeatureList).highlighted_child
            if highlighted is not None:
                self.toggle_section(highlighted.category)
        elif key == "u" and self.update_url:
            event.stop()
            self.open_update_page()
        elif key == "j":
            event.stop()
            self.query_one(ListView).action_cursor_down()
        elif key == "k":
            event.stop()
            self.query_one(ListView).action_cursor_up()
        elif key in {"h", "l"}:
            event.stop()
            self.query_one(FeatureList).action_cursor_column(key == "l")
        elif key in {"/", "slash"}:
            event.stop()
            choices = [
                (f"{feature.number:>2}  {feature.title}", feature.number)
                for feature in FEATURES
            ]
            self.push_screen(
                SearchScreen("Find Module", "Module name or number", choices),
                self.select_feature,
            )
        elif key in {"?", "question_mark"}:
            event.stop()
            self.open_help()
        elif key == "q":
            event.stop()
            self.exit()

    def append_shortcut(self, digit):
        if not self.shortcut_buffer:
            self.query_one("#feature-list", ListView).blur()
        valid_commands = [
            str(number) for number in range(1, MAX_FEATURE_NUMBER + 1)
        ] + ["99"]
        candidate = self.shortcut_buffer + digit
        if not any(command.startswith(candidate) for command in valid_commands):
            candidate = digit
        self.shortcut_buffer = candidate
        exact = next(
            (feature.title for feature in FEATURES if str(feature.number) == candidate),
            "Exit" if candidate == "99" else "",
        )
        self.query_one("#shortcut-bar", Static).update(
            f"Shortcut: {candidate}_" + (f"    {exact}" if exact else "")
        )
        self.set_class(True, "entering-shortcut")

    def clear_shortcut(self):
        self.shortcut_buffer = ""
        self.query_one("#shortcut-bar", Static).update("")
        self.set_class(False, "entering-shortcut")

    def select_feature(self, number, reveal=True):
        if number is None:
            return
        feature_item = self.query_one(f"#feature-{number}", FeatureItem)
        feature_list = self.query_one("#feature-list", FeatureList)
        if reveal:
            self.set_section_collapsed(feature_item.category, False)
        feature_list.highlight(feature_item)
        feature_list.focus()
        self.show_feature(number)

    def require_connection(self):
        if self.connected:
            return True
        self.add_activity("warning", "Start the League Client before using this module")
        return False

    def run_feature_action(
        self,
        description,
        action,
        success_message,
        on_success=None,
        on_error=None,
        requires_connection=True,
    ):
        if requires_connection and not self.require_connection():
            return
        progress = self.set_timer(
            PROGRESS_NOTICE_SECONDS,
            lambda: self.add_activity("info", description),
        )

        def work():
            try:
                result = action()
            except Exception as error:
                self.call_from_thread(progress.stop)
                self.call_from_thread(
                    self.action_failed, description, error, on_error
                )
            else:
                self.call_from_thread(progress.stop)
                self.call_from_thread(
                    self.action_succeeded,
                    result,
                    success_message,
                    on_success,
                )

        self.run_worker(
            work,
            name=description,
            group="actions",
            thread=True,
            exit_on_error=False,
        )

    def action_failed(self, description, error, on_error=None):
        self.add_activity("error", f"{description}: {error}")
        if on_error:
            on_error(error)

    def action_succeeded(self, result, success_message, on_success):
        message = success_message(result) if callable(success_message) else success_message
        if message:
            self.add_activity("success", message)
        if on_success:
            on_success(result)
        self.refresh_feature_states()

    def activate_feature(self, number):
        if number not in OFFLINE_FEATURES and not self.require_connection():
            return
        actions = {
            1: self.toggle_auto_accept,
            2: lambda: self.open_champion_search("instalock"),
            3: lambda: self.open_champion_search("autoban"),
            4: self.open_ragequeue,
            5: self.open_auto_role_swap,
            6: self.open_profile_icon,
            7: self.open_client_icon,
            8: self.open_background_search,
            9: self.open_riot_id,
            10: self.open_badges,
            11: self.open_status,
            12: self.run_lobby_reveal,
            13: self.confirm_restart,
            14: self.confirm_kill_league,
            15: self.confirm_start_league,
            16: self.toggle_chat,
            17: self.prepare_remove_friends,
            18: self.open_settings,
            19: self.open_help,
        }
        actions[number]()

    def toggle_feature(self, number):
        if number in OFFLINE_FEATURES:
            return
        if not self.require_connection():
            return
        if number == 1:
            self.toggle_auto_accept()
        # Space and right click turn a module on with its saved settings;
        # the dialog opens only when nothing has been saved yet.
        elif number == 2:
            # A saved Instalock always has a champion, "Random" by default.
            self.champion_automation.toggle_instalock()
            self.refresh_feature_states()
        elif number == 3:
            automation = self.champion_automation
            if automation.auto_ban_enabled or automation.has_auto_ban_champion:
                automation.toggle_auto_ban()
                self.refresh_feature_states()
            else:
                self.open_champion_search("autoban")
        elif number == 4:
            if self.ragequeue.enabled:
                self.ragequeue.disable()
            elif self.ragequeue.has_saved_settings:
                self.ragequeue.enable()
            else:
                self.open_ragequeue()
                return
            self.refresh_feature_states()
        elif number == 5:
            if self.role_swap.enabled:
                self.role_swap.disable()
            elif self.role_swap.preferences:
                self.role_swap.enable()
            else:
                self.open_auto_role_swap()
                return
            self.refresh_feature_states()
        elif number == 16:
            self.toggle_chat()

    def toggle_auto_accept(self):
        self.auto_accept.toggle_auto_accept()
        self.refresh_feature_states()

    def open_champion_search(self, mode):
        def show_search(champions):
            names = [name.title() for name in champions]
            if mode == "instalock":
                self.push_screen(
                    InstalockScreen(
                        names,
                        self.champion_automation.instalock_champion,
                        self.champion_automation.fallback_champion,
                    ),
                    self.save_instalock,
                )
                return
            self.push_screen(
                AutoBanScreen(names, self.champion_automation.auto_ban_champion),
                lambda values: self.save_champion(values[0]) if values else None,
            )

        self.run_feature_action(
            "Loading champions",
            self.champion_automation.update_champion_list,
            "",
            show_search,
        )

    def save_instalock(self, values):
        if values is None:
            return
        self.run_feature_action(
            "Configuring Instalock",
            lambda: self.champion_automation.configure_instalock(*values),
            "",
        )

    def save_champion(self, champion):
        if not champion:
            return
        self.run_feature_action(
            "Configuring AutoBan",
            lambda: self.champion_automation.set_auto_ban_champion(champion),
            "",
        )

    def open_ragequeue(self):
        queues = [(name, queue_id) for name, queue_id in RageQueue.QUEUE_TYPES.values()]
        positions = [
            (name, position) for name, position in RageQueue.POSITION_TYPES.values()
        ]
        values = (
            self.ragequeue.queue_id,
            self.ragequeue.first_position,
            self.ragequeue.second_position,
        )
        self.push_screen(
            RagequeueScreen(
                queues,
                positions,
                values,
                RageQueue.POSITIONLESS_QUEUE_IDS,
            ),
            self.save_ragequeue,
        )

    def save_ragequeue(self, values):
        if not values:
            return
        queue_id, first, second = values
        if not RageQueue.requires_positions(queue_id):
            action = lambda: self.ragequeue.set_queue(queue_id)
        else:
            action = lambda: self.ragequeue.configure(queue_id, first, second)
        self.run_feature_action(
            "Saving Ragequeue",
            action,
            lambda _result: f"Ragequeue enabled for {self.ragequeue.queue_name}",
        )

    def open_auto_role_swap(self):
        positions = [(name, position) for position, name in POSITION_NAMES.items()]
        self.push_screen(
            AutoRoleSwapScreen(positions, self.role_swap.preferences),
            self.save_auto_role_swap,
        )

    def save_auto_role_swap(self, preferences):
        if not preferences:
            return
        self.run_feature_action(
            "Saving Auto Role Swap",
            lambda: self.role_swap.configure(preferences),
            "",
        )

    def open_profile_icon(self):
        self.push_screen(
            InputFormScreen(
                "Profile Icon",
                "",
                [("icon", "Icon ID", "For example: 29", "")],
                "Change icon",
                self.validate_icon_form,
            ),
            lambda values: self.submit_icon(values, client_only=False),
        )

    def open_client_icon(self):
        self.push_screen(
            InputFormScreen(
                "Client-Only Icon",
                "Only you see this icon, and only in the League Client.",
                [("icon", "Icon ID", "For example: 29", "")],
                "Change icon",
                self.validate_icon_form,
            ),
            lambda values: self.submit_icon(values, client_only=True),
        )

    def submit_icon(self, values, client_only):
        if not values:
            return
        action = icon_client if client_only else change_profile_icon
        label = "Client icon" if client_only else "Profile icon"
        self.run_feature_action(
            f"Changing {label.lower()}",
            lambda: action(values["icon"]),
            lambda icon_id: f"{label} changed to {icon_id}",
        )

    def open_background_search(self):
        screen = SearchScreen(
            "Profile Background",
            "Champion or skin name",
            [],
            loading_message="Loading skins...",
        )
        self.push_screen(screen, self.save_background)

        def show_skins(skins):
            choices = [
                (f"{skin['champion']} - {skin['name']}  [{skin['id']}]", skin)
                for skin in skins
            ]
            if screen.is_mounted:
                screen.set_choices(choices)

        self.run_feature_action(
            "Loading skins",
            fetch_all_champion_skins,
            "",
            show_skins,
            lambda error: screen.set_error(error) if screen.is_mounted else None,
        )

    def save_background(self, skin):
        if not skin:
            return
        self.run_feature_action(
            "Changing profile background",
            lambda: change_profile_background(skin["id"]),
            f"Profile background changed to {skin['champion']} - {skin['name']}",
        )

    def open_riot_id(self):
        self.push_screen(
            InputFormScreen(
                "Riot ID",
                "",
                [
                    ("name", "Game name", "Up to 16 characters", "", 16),
                    ("tag", "Tag", "Up to 5 characters", "", 5),
                ],
                "Change Riot ID",
                self.validate_riot_id_form,
            ),
            self.save_riot_id,
        )

    @staticmethod
    def validate_icon_form(values):
        try:
            if int(values["icon"]) < 1:
                raise ValueError
        except ValueError:
            return "Icon ID must be a positive number."
        return ""

    @staticmethod
    def validate_riot_id_form(values):
        name = values["name"].strip()
        tag = values["tag"].strip().lstrip("#")
        if not name or not tag:
            return "Game name and tag are required."
        if len(name) > 16:
            return "Game name must be 16 characters or fewer."
        if len(tag) > 5:
            return "Tag must be 5 characters or fewer."
        return ""

    def save_riot_id(self, values):
        if not values:
            return
        self.run_feature_action(
            "Changing Riot ID",
            lambda: change_riotid(values["name"], values["tag"]),
            lambda riot_id: f"Riot ID changed to {riot_id}",
        )

    def open_badges(self):
        self.push_screen(BadgeScreen(), self.save_badges)

    def save_badges(self, values):
        if not values:
            return
        mode, glitched_id = values
        self.run_feature_action(
            "Updating profile badges",
            lambda: change_profile_badges(mode, glitched_id),
            "Profile badges updated",
        )

    def open_status(self):
        self.push_screen(StatusScreen(), self.save_status)

    def save_status(self, status):
        if status is None:
            return
        self.run_feature_action(
            "Updating status message",
            lambda: change_status(status),
            "Status message updated",
        )

    def action_open_profile(self, riot_id):
        provider = self.config.get("lobby_reveal", {}).get("provider", "porofessor")
        if provider not in REVEAL_PROVIDERS:
            provider = "porofessor"
        api = self.champion_automation.rengar

        def open_profile():
            response = api.lcu_request("GET", "/riotclient/region-locale", "")
            region = response.json().get("webRegion", "") if response.status_code == 200 else ""
            if not region:
                raise RuntimeError("Could not read the account region")
            webbrowser.open(build_profile_url(provider, region, riot_id))

        self.run_feature_action(f"Opening {riot_id}", open_profile, "")

    def run_lobby_reveal(self):
        provider = self.config.get("lobby_reveal", {}).get(
            "provider", "porofessor"
        )
        if provider not in REVEAL_PROVIDERS:
            provider = "porofessor"
        self.run_feature_action(
            "Opening multi-search",
            lambda: reveal(provider=provider),
            f"Multi-Search opened in {REVEAL_PROVIDERS.get(provider, 'Porofessor')}",
        )

    def open_help(self):
        self.push_screen(HelpScreen())

    def open_settings(self):
        provider = self.config.get("lobby_reveal", {}).get(
            "provider", "porofessor"
        )
        if provider not in REVEAL_PROVIDERS:
            provider = "porofessor"
        delays = {
            "auto_accept": get_automation_delay(
                self.config, "auto_accept", 0.0
            ),
            "instalock": get_automation_delay(self.config, "instalock", 0.3),
            "autoban": get_automation_delay(self.config, "autoban", 0.3),
        }
        notifications = {
            level: bool(self.config.get("notifications", {}).get(level, True))
            for level in ("info", "warning", "error")
        }
        self.push_screen(
            SettingsScreen(
                provider,
                delays,
                notifications,
                bool(self.config.get("updates", {}).get("check_on_startup", True)),
                self.footer_enabled(),
                self.role_swap.retry_interval,
                [("OFF", 0)] + [
                    (f"{seconds}s", seconds)
                    for seconds in range(MIN_RETRY_INTERVAL, MAX_RETRY_INTERVAL + 1)
                ],
            ),
            self.save_settings,
        )

    def save_settings(self, settings):
        if not settings:
            return
        self.config.setdefault("lobby_reveal", {})["provider"] = settings[
            "provider"
        ]
        self.config.setdefault("auto_accept", {})["delay_seconds"] = settings[
            "auto_accept_delay"
        ]
        self.config.setdefault("instalock", {})["delay_seconds"] = settings[
            "instalock_delay"
        ]
        self.config.setdefault("autoban", {})["delay_seconds"] = settings[
            "autoban_delay"
        ]
        self.config["notifications"] = dict(settings["notifications"])
        self.config.setdefault("updates", {})["check_on_startup"] = settings[
            "check_updates"
        ]
        self.config.setdefault("interface", {})["show_footer"] = settings[
            "show_footer"
        ]
        self.role_swap.set_retry_interval(settings.get("role_swap_retry", 0))
        save_config(self.config)
        self.update_layout(self.size)
        self.add_activity("success", "Configuration saved")
        self.refresh_feature_states()

    def confirm_restart(self):
        self.push_screen(
            ConfirmScreen(
                "Restart Client UX",
                "The League Client interface will close briefly and restart.",
                "Restart UX",
            ),
            lambda confirmed: self.run_feature_action(
                "Restarting Client UX", restart, "Client UX is restarting"
            )
            if confirmed
            else None,
        )

    def confirm_kill_league(self):
        if not find_league_processes(include_riot_client=True):
            self.add_activity("info", "League and the Riot Client are not running")
            return
        self.push_screen(
            ConfirmScreen(
                "Kill League",
                "The League Client, the Riot Client and any game in progress "
                "will close at once.",
                "Kill League",
            ),
            lambda confirmed: self.kill_league() if confirmed else None,
        )

    def kill_league(self):
        self.run_feature_action(
            "Closing League",
            kill_league,
            lambda closed: (
                "League and the Riot Client closed"
                if closed
                else "League and the Riot Client were not running"
            ),
            requires_connection=False,
        )

    def confirm_start_league(self):
        if not find_league_processes():
            self.start_league()
            return
        self.push_screen(
            ConfirmScreen(
                "Start League",
                "League is already running. It will close, along with the Riot "
                "Client and any game in progress, and start again.",
                "Restart League",
            ),
            lambda confirmed: self.start_league() if confirmed else None,
        )

    def start_league(self):
        self.run_feature_action(
            "Starting League",
            start_league,
            lambda closed: "League is restarting" if closed else "League is starting",
            requires_connection=False,
        )

    def toggle_chat(self):
        if self.chat is None:
            self.add_activity("warning", "Riot chat is not currently available")
            return
        self.run_feature_action(
            "Changing chat connection",
            self.chat.toggle_chat,
            lambda disconnected: "Chat disconnected" if disconnected else "Chat reconnected",
        )

    def prepare_remove_friends(self):
        def confirm(friends):
            count = len(friends)
            if count == 0:
                self.add_activity("info", "There are no friends to remove")
                return
            self.push_screen(
                ConfirmScreen(
                    "Remove All Friends",
                    f"This permanently removes all {count} friends from the account.",
                    f"Remove {count}",
                ),
                lambda confirmed: self.remove_friends(friends) if confirmed else None,
            )

        self.run_feature_action("Reading friends list", get_friends, "", confirm)

    def remove_friends(self, friends):
        self.run_feature_action(
            "Removing all friends",
            lambda: remove_all_friends(friends),
            lambda counts: f"Removed {counts[0]} friends; {counts[1]} failed",
        )
