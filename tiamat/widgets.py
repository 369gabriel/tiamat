import io
import math
import time
from dataclasses import dataclass

from rich.console import Console, Group
from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.geometry import Size
from textual.layouts.vertical import VerticalLayout
from textual.message import Message
from textual.widgets import Label, ListItem, ListView, Static

from ClientState import DISCONNECTED

ACCENT = "#d14b4b"
TEXT = "#e7e7ea"
MUTED = "#8b8b96"
SUCCESS = "#70a87b"
WARNING = "#c9a45c"
INFO = "#7296b8"


@dataclass(frozen=True)
class Feature:
    number: int
    category: str
    title: str
    description: str
    kind: str = "action"
    destructive: bool = False


FEATURES = (
    Feature(1, "AUTOMATION", "Auto Accept", "Automatically accepts ready checks when a match is found.", "toggle"),
    Feature(2, "AUTOMATION", "Instalock", "Locks your preferred champion, with an optional fallback if the main pick is unavailable.", "configure"),
    Feature(3, "AUTOMATION", "AutoBan", "Automatically bans your preferred champion during champion select.", "configure"),
    Feature(4, "AUTOMATION", "Ragequeue", "Creates your preferred lobby and resumes matchmaking after games.", "configure"),
    Feature(5, "AUTOMATION", "Auto Role Swap", "Asks teammates in your preferred roles to swap during champion select, and accepts swaps that improve your role.", "configure"),
    Feature(6, "CUSTOMIZATION", "Profile Icon", "Changes the profile icon visible on your Riot account.", "configure"),
    Feature(7, "CUSTOMIZATION", "Client-Only Icon", "Changes the icon shown only inside the local League Client.", "configure"),
    Feature(8, "CUSTOMIZATION", "Profile Background", "Searches champion skins and applies one as your profile background.", "configure"),
    Feature(9, "CUSTOMIZATION", "Riot ID", "Changes the game name and tag displayed on your Riot account.", "configure"),
    Feature(10, "CUSTOMIZATION", "Profile Badges", "Clears, duplicates, or applies glitched profile badges.", "configure"),
    Feature(11, "CUSTOMIZATION", "Status Message", "Updates the multiline status displayed to your friends.", "configure"),
    Feature(12, "GAME TOOLS", "Multi-Search", "Opens everyone in the current champion select on the multi-search website chosen in Configuration."),
    Feature(13, "GAME TOOLS", "Restart Client UX", "Restarts the League Client interface without closing the game.", destructive=True),
    Feature(14, "GAME TOOLS", "Kill League", "Closes the League Client, the game and the Riot Client, even when they are frozen.", destructive=True),
    Feature(15, "GAME TOOLS", "Start League", "Launches League of Legends, closing the running League and Riot Client first if they are open.", destructive=True),
    Feature(16, "SOCIAL", "Disconnect Chat", "Appears offline by suspending the Riot chat connection.", "toggle"),
    Feature(17, "SOCIAL", "Remove All Friends", "Permanently removes every friend from the account.", destructive=True),
    Feature(18, "SETTINGS", "Configuration", "Configures Multi-Search, automation delays, Auto Role Swap retries, notifications, updates and the footer.", "configure"),
    Feature(19, "SETTINGS", "Help", "Lists every module, what it does and its controls.", "info"),
)

# Solid triangles: common Windows terminal fonts lack a matching thin pair.
EXPANDED_ARROW = "▾"
COLLAPSED_ARROW = "▸"
CATEGORIES = tuple(dict.fromkeys(feature.category for feature in FEATURES))
MAX_FEATURE_NUMBER = max(feature.number for feature in FEATURES)
# Modules that work without a League Client connection.
OFFLINE_FEATURES = frozenset({14, 15, 18, 19})

# Categories shown in the right-hand column when the menu has two columns.
RIGHT_COLUMN_CATEGORIES = frozenset({"GAME TOOLS", "SOCIAL", "SETTINGS"})
COLUMN_GUTTER = 2
# Narrower than this, a module name and its state no longer fit in half the menu.
MIN_TWO_COLUMN_WIDTH = 72
COMPACT_WIDTH = 85
# Rows used above the menu: header and panel padding.
MENU_CHROME_ROWS = 4
FOOTER_ROWS = 2
# Without the footer, this is kept free for the number shortcut bar.
SHORTCUT_BAR_ROWS = 1


def _menu_rows(features):
    """Rows needed by the modules and their headings, and gaps between groups."""
    categories = len({feature.category for feature in features})
    return len(features) + categories, categories - 1


def menu_layout(width, height, show_footer=True):
    """Return ``(two_columns, spaced)`` for a terminal size."""
    bottom_rows = FOOTER_ROWS if show_footer else SHORTCUT_BAR_ROWS
    available = height - MENU_CHROME_ROWS - bottom_rows
    rows, gaps = _menu_rows(FEATURES)
    two_columns = width >= MIN_TWO_COLUMN_WIDTH and (
        width <= COMPACT_WIDTH or available < rows
    )
    if two_columns:
        right = [f for f in FEATURES if f.category in RIGHT_COLUMN_CATEGORIES]
        left = [f for f in FEATURES if f.category not in RIGHT_COLUMN_CATEGORIES]
        return True, available >= max(sum(_menu_rows(left)), sum(_menu_rows(right)))
    return False, available >= rows + gaps


def feature_controls(feature):
    if feature.kind == "toggle":
        controls = "ENTER / SPACE  toggle"
    elif feature.kind == "configure":
        controls = "ENTER  configure"
        if feature.number in {2, 3, 4, 5}:
            controls += "   SPACE  enable with saved settings / disable"
    elif feature.kind == "info":
        controls = "ENTER  open"
    else:
        controls = "ENTER  run"
    if feature.destructive:
        controls += "   asks for confirmation"
    return controls


class CategoryItem(ListItem):
    """A section heading; clicking it collapses or expands the section."""

    class ToggleRequested(Message):
        def __init__(self, category):
            super().__init__()
            self.category = category

    def __init__(self, title, collapsed=False):
        self.category = title
        self.collapsed = collapsed
        super().__init__(classes="category-item")

    def compose(self) -> ComposeResult:
        yield Static(self.category, classes="category-label")
        yield Static(self._button_text(), classes="category-toggle")

    def _button_text(self):
        return COLLAPSED_ARROW if self.collapsed else EXPANDED_ARROW

    def set_collapsed(self, collapsed):
        self.collapsed = collapsed
        self.query_one(".category-toggle", Static).update(self._button_text())

    def on_click(self, event):
        # Skip ListItem's own handler, which would highlight and open the row.
        event.stop()
        event.prevent_default()
        self.post_message(self.ToggleRequested(self.category))


class FeatureItem(ListItem):
    class ToggleRequested(Message):
        def __init__(self, feature_number):
            super().__init__()
            self.feature_number = feature_number

    def __init__(self, feature, collapsed=False):
        self.feature = feature
        self.category = feature.category
        super().__init__(id=f"feature-{feature.number}", classes="feature-item")
        self.display = not collapsed

    def compose(self) -> ComposeResult:
        yield Label(f"{self.feature.number:>2}  {self.feature.title}", classes="feature-name")
        yield Label("", id=f"state-{self.feature.number}", classes="feature-state")

    def on_mouse_down(self, event):
        if event.button == 3:
            event.stop()
            self.suppress_click()
            self.post_message(self.ToggleRequested(self.feature.number))


def _in_right_column(item):
    return item.category in RIGHT_COLUMN_CATEGORIES


class TwoColumnLayout(VerticalLayout):
    """Stacks items vertically, then moves the right-hand ones up beside the rest."""

    name = "two-column"

    def arrange(self, parent, children, size, greedy=True):
        column_width = max(1, (size.width - COLUMN_GUTTER) // 2)
        placements = super().arrange(
            parent, children, Size(column_width, size.height), greedy
        )
        top = next(
            (p.region.y for p in placements if _in_right_column(p.widget)), 0
        )
        shift = (column_width + COLUMN_GUTTER, -top)
        return [
            p._replace(region=p.region.translate(shift))
            if _in_right_column(p.widget)
            else p
            for p in placements
        ]


class FeatureList(ListView):
    """The module menu: one flat list, drawn in one or two columns."""

    BINDINGS = [
        Binding("left", "cursor_column(False)", "Left column", show=False),
        Binding("right", "cursor_column(True)", "Right column", show=False),
    ]

    two_columns = False
    _two_column_layout = TwoColumnLayout()

    @property
    def layout(self):
        # Styles only accept Textual's built-in layouts, so choose ours here.
        return self._two_column_layout if self.two_columns else super().layout

    def on_mount(self):
        # The first heading of each column never needs a gap above it.
        seen = set()
        for item in self.query(CategoryItem):
            column = _in_right_column(item)
            item.set_class(column not in seen, "column-start")
            seen.add(column)

    def set_menu_layout(self, two_columns, spaced):
        self.set_class(spaced, "spaced")
        self.set_class(two_columns, "two-columns")
        if two_columns != self.two_columns:
            self.two_columns = two_columns
            self.refresh(layout=True)
        self.call_after_refresh(self._show_highlighted)

    def _show_highlighted(self):
        if self.highlighted_child is not None:
            self.scroll_to_widget(self.highlighted_child, animate=False)

    def _category_heading(self, category):
        return next(
            item for item in self.query(CategoryItem) if item.category == category
        )

    def is_collapsed(self, category):
        return self._category_heading(category).collapsed

    def set_collapsed(self, category, collapsed):
        """Hide or show a section, keeping the highlight on a visible row."""
        heading = self._category_heading(category)
        modules = [
            item for item in self.query(FeatureItem) if item.category == category
        ]
        current = self.highlighted_child
        heading.set_collapsed(collapsed)
        for item in modules:
            item.display = not collapsed
        if collapsed and current in modules:
            self.highlight(heading)
        elif not collapsed and current is heading:
            self.highlight(modules[0])
        else:
            return
        self.call_after_refresh(self._show_highlighted)

    def highlight(self, item):
        """Highlight a row, or its heading while its section is collapsed."""
        if not self._selectable(item):
            item = self._category_heading(item.category)
        self.index = self.children.index(item)

    @staticmethod
    def _selectable(item):
        # A heading can be reached only while it stands in for its modules.
        return item.collapsed if isinstance(item, CategoryItem) else item.display

    def _column(self, right):
        return [
            item
            for item in self.children
            if self._selectable(item) and _in_right_column(item) == right
        ]

    def _move(self, step):
        current = self.highlighted_child
        if current is None:
            return
        if self.two_columns:
            rows = self._column(_in_right_column(current))
        else:
            rows = [item for item in self.children if self._selectable(item)]
        position = rows.index(current) + step
        if 0 <= position < len(rows):
            self.index = self.children.index(rows[position])

    def action_cursor_down(self):
        self._move(1)

    def action_cursor_up(self):
        self._move(-1)

    def action_cursor_column(self, right):
        """Highlight the closest row in the other column."""
        current = self.highlighted_child
        if (
            not self.two_columns
            or current is None
            or _in_right_column(current) == right
        ):
            return
        row = current.virtual_region.y
        target = min(
            self._column(right), key=lambda item: abs(item.virtual_region.y - row)
        )
        self.index = self.children.index(target)


def _heading(title, detail=None, style=f"bold {TEXT}"):
    heading = Text(title, style=style)
    if detail:
        heading.append("   ")
        heading.append(detail, style=MUTED)
    return heading


def _countdown(deadline_ms, now_ms):
    if deadline_ms is None:
        return None
    seconds = max(0, math.ceil((deadline_ms - now_ms) / 1000))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _automation_block(automations):
    active = [(label, value) for label, value in automations if value]
    if not active:
        return []
    grid = Table.grid(padding=(0, 3))
    grid.add_column(style=MUTED, no_wrap=True)
    grid.add_column(style=SUCCESS)
    for label, value in active:
        grid.add_row(label, value)
    return [Text(""), Text("ON", style=f"bold {MUTED}"), grid]


def _rank_text(entry):
    if entry is None:
        return Text("Unranked", style=MUTED)
    tier = entry.tier.title()
    text = Text(f"{tier} {entry.division}".strip(), style=f"bold {TEXT}")
    text.append(f"  {entry.league_points} LP", style=TEXT)
    if entry.winrate is not None:
        text.append(f"   {entry.wins}W {entry.losses}L  {entry.winrate}%", style=MUTED)
    elif entry.wins:
        text.append(f"   {entry.wins}W", style=MUTED)
    return text


def _render_disconnected(automations):
    return [
        _heading("WAITING FOR LEAGUE CLIENT", style=f"bold {WARNING}"),
        Text("Start the League Client; tiamat connects automatically.", style=MUTED),
        *_automation_block(automations),
    ]


def _render_home(snapshot, automations):
    home = snapshot.home
    parts = [_heading(snapshot.phase_label or "HOME"), Text("")]
    if home is not None:
        if home.riot_id:
            parts.append(Text(home.riot_id, style=f"bold {TEXT}"))
        details = []
        if home.level is not None:
            level = f"Level {home.level}"
            if home.level_progress is not None:
                level += f"  ({home.level_progress}% to next)"
            details.append(level)
        if home.chat_status and home.chat_status != "online":
            details.append(f"chat {home.chat_status}")
        if details:
            parts.append(Text("   ".join(details), style=MUTED))

        ranks = Table.grid(padding=(0, 3))
        ranks.add_column(style=MUTED, no_wrap=True)
        ranks.add_column()
        ranks.add_row("Solo/Duo", _rank_text(home.solo))
        ranks.add_row("Flex", _rank_text(home.flex))
        parts += [Text(""), Text("RANKED", style=f"bold {MUTED}"), ranks]
    return parts + _automation_block(automations)


TIER_SHORT = {
    "IRON": "I",
    "BRONZE": "B",
    "SILVER": "S",
    "GOLD": "G",
    "PLATINUM": "P",
    "EMERALD": "E",
    "DIAMOND": "D",
    "MASTER": "M",
    "GRANDMASTER": "GM",
    "CHALLENGER": "C",
}
DIVISION_NUMBERS = {"I": "1", "II": "2", "III": "3", "IV": "4"}


def _short_rank(member):
    """Compact elo such as ``G2 45LP`` for a champ-select row."""
    if not member.rank_loaded:
        return Text("…", style=MUTED)
    rank = member.rank
    if rank is None:
        return Text("unranked", style=MUTED)
    tier = TIER_SHORT.get(rank.tier, rank.tier.title())
    division = DIVISION_NUMBERS.get(rank.division, "")
    text = Text(f"{tier}{division}", style=f"bold {TEXT}")
    text.append(f" {rank.league_points}LP", style=TEXT)
    return text


def _short_winrate(member):
    rank = member.rank if member.rank_loaded else None
    if rank is None:
        return Text("")
    if rank.winrate is None:
        # Losses are not available for this player, so a winrate would be made up.
        return Text(f"{rank.wins}W", style=MUTED) if rank.wins else Text("")
    rate = rank.winrate
    style = SUCCESS if rate >= 55 else ACCENT if rate <= 45 else TEXT
    text = Text(f"{rate}%", style=style)
    text.append(f" {rank.games}g", style=MUTED)
    return text


def _player_name(member):
    if not member.name:
        return Text("hidden", style=MUTED)
    style = Style.parse(f"bold {TEXT}" if member.is_local else TEXT)
    # Clicking a name opens that player's profile. The link is a span on the
    # name only, so the table's padding after it is not underlined on hover.
    link = Style(meta={"@click": f"app.open_profile({member.name!r})"})
    text = Text()
    text.append(member.name, style=style + link)
    return text


def _marker(member):
    return Text(">", style=f"bold {ACCENT}") if member.is_local else Text(" ")


def _champion_text(member):
    if member.state == "locked":
        return Text(member.champion, style=f"bold {TEXT}")
    if member.champion:
        return Text(member.champion, style=f"italic {MUTED}")
    return Text("—", style=MUTED)


def _team_table(view, header):
    """One row per slot, when the client tells us who is in each slot."""
    team = Table.grid(padding=(0, 1))
    team.add_column(no_wrap=True)  # local marker
    team.add_column(style=MUTED, no_wrap=True, min_width=4)  # position
    team.add_column(no_wrap=True, overflow="ellipsis", min_width=10)  # riot id
    team.add_column(no_wrap=True, min_width=9)  # elo
    team.add_column(no_wrap=True, min_width=9)  # winrate
    team.add_column(no_wrap=True)  # champion: bold when locked, dim when hovered
    team.add_row(
        "", "", Text("PLAYER", style=header), Text(view.rank_queue, style=header),
        Text("WR", style=header), Text("CHAMPION", style=header),
    )
    for member in view.team:
        team.add_row(
            _marker(member),
            member.position,
            _player_name(member),
            _short_rank(member),
            _short_winrate(member),
            _champion_text(member),
        )
    return team


def _players_table(view, header):
    players = Table.grid(padding=(0, 1))
    players.add_column(no_wrap=True)  # local marker
    players.add_column(no_wrap=True, overflow="ellipsis", min_width=10)
    players.add_column(no_wrap=True, min_width=9)
    players.add_column(no_wrap=True)
    players.add_row(
        "", Text("PLAYERS", style=header), Text(view.rank_queue, style=header),
        Text("WR", style=header),
    )
    named = [member for member in view.team if member.name]
    for member in named + list(view.unmatched):
        players.add_row(
            _marker(member), _player_name(member), _short_rank(member), _short_winrate(member)
        )
    return [players]


def _picks_table(view, header):
    picks = Table.grid(padding=(0, 1))
    picks.add_column(no_wrap=True)  # local marker
    picks.add_column(style=MUTED, no_wrap=True, min_width=4)
    picks.add_column(no_wrap=True)
    picks.add_row("", "", Text("PICKS  names hidden by ranked", style=header))
    for member in view.team:
        picks.add_row(_marker(member), member.position, _champion_text(member))
    return picks


def _render_champ_select(snapshot, now_ms):
    view = snapshot.champ_select
    detail = "  ".join(
        part for part in (view.action, _countdown(view.deadline_ms, now_ms)) if part
    )
    parts = [_heading("CHAMP SELECT", detail), Text("")]

    header = f"bold {MUTED}"
    if view.unmatched:
        # Ranked hid the names: list everyone from the champ-select chat (the
        # same names Multi-Search opens), and show lanes and picks separately,
        # since the client gives no way to tell which name is in which slot.
        parts += _players_table(view, header)
        parts += [Text(""), _picks_table(view, header)]
    else:
        parts.append(_team_table(view, header))

    return parts


def render_live(snapshot, automations=(), now_ms=None):
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    if not snapshot.connected:
        parts = _render_disconnected(automations)
    elif snapshot.champ_select is not None:
        parts = _render_champ_select(snapshot, now_ms)
    else:
        parts = _render_home(snapshot, automations)
    return Group(*parts)


def render_live_text(snapshot, automations=(), width=70, now_ms=None):
    console = Console(width=width, color_system=None, file=io.StringIO())
    console.print(render_live(snapshot, automations, now_ms))
    return console.file.getvalue()


class LivePanel(Static):
    def __init__(self, **kwargs):
        super().__init__("", **kwargs)
        self.snapshot = DISCONNECTED
        self.automations = ()

    def on_mount(self):
        self.set_interval(1, self._tick)
        self.refresh_view()

    def set_state(self, snapshot=None, automations=None):
        if snapshot is not None:
            self.snapshot = snapshot
        if automations is not None:
            self.automations = tuple(automations)
        self.refresh_view()

    def _tick(self):
        view = self.snapshot.champ_select
        if view is not None and view.deadline_ms is not None:
            self.refresh_view()

    def refresh_view(self):
        self.update(render_live(self.snapshot, self.automations))

    def plain_text(self, width=70):
        return render_live_text(self.snapshot, self.automations, width)
