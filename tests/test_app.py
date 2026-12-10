import asyncio

import pytest
from textual.widgets import Button, Input, Select, Static

import app as app_module
from app import TiamatApp
from screens import (
    AutoBanScreen,
    DelayStepper,
    SearchScreen,
    SettingsScreen,
    StatusScreen,
    ToggleSwitch,
)
from ClientState import ChampSelectView, ClientSnapshot, HomeView, TeamMember
from widgets import (
    CATEGORIES,
    COLLAPSED_ARROW,
    EXPANDED_ARROW,
    FOOTER_ROWS,
    MENU_CHROME_ROWS,
    CategoryItem,
    FeatureItem,
    FeatureList,
    LivePanel,
)
from screens import HelpScreen, InstalockScreen
from unittest.mock import Mock


def run_app_test(test, size=(120, 40), collapsed=()):
    async def runner():
        app = TiamatApp(connect_on_mount=False)
        # Layout tests must not depend on the interface settings in config.json.
        app.config["interface"] = {
            "show_footer": True,
            "collapsed_sections": collapsed,
        }
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await test(app, pilot)

    asyncio.run(runner())


def test_app_mounts_grouped_numbered_interface():
    async def check(app, _pilot):
        assert not app.query("#brand")
        header = app.query_one("#header")
        assert (
            app.query_one("#connection").region.right
            == header.content_region.right
        )
        assert len(app.query(FeatureItem)) == 19
        assert app.query_one("#feature-1", FeatureItem).feature.title == "Auto Accept"
        assert app.query_one("#feature-5", FeatureItem).feature.title == "Auto Role Swap"
        assert app.query_one("#feature-14", FeatureItem).feature.title == "Kill League"
        assert app.query_one("#feature-15", FeatureItem).feature.title == "Start League"
        assert app.query_one("#feature-17", FeatureItem).feature.title == "Remove All Friends"
        assert app.query_one("#feature-18", FeatureItem).feature.title == "Configuration"
        assert app.query_one("#feature-19", FeatureItem).feature.title == "Help"
        assert app.query_one("#feature-12", FeatureItem).feature.title == "Multi-Search"
        assert "League Client not detected" in str(
            app.query_one("#connection", Static).render()
        )
        keybar = str(app.query_one("#keybar", Static).render())
        assert "left click open" in keybar
        assert "right click toggle" in keybar

    run_app_test(check)


def test_module_navigation_does_not_wrap_above_first_row():
    async def check(app, pilot):
        assert app.selected_feature_number == 1
        await pilot.press("up")
        await pilot.pause()
        assert app.selected_feature_number == 1

    run_app_test(check)


def test_right_click_uses_the_same_toggle_path_as_space():
    async def check(app, pilot):
        app.connected = True
        toggled = []
        activated = []
        app.toggle_feature = toggled.append
        app.activate_feature = activated.append

        clicked = await pilot.click("#feature-3", button=3)
        await pilot.pause()

        assert clicked
        assert app.selected_feature_number == 3
        assert toggled == [3]
        assert activated == []

    run_app_test(check)


def test_left_click_runs_module_only_once():
    async def check(app, pilot):
        app.connected = True
        activated = []
        app.activate_feature = activated.append

        clicked = await pilot.click("#feature-5", button=1)
        await pilot.pause()

        assert clicked
        assert app.selected_feature_number == 5
        assert activated == [5]

    run_app_test(check)


def test_multi_digit_shortcut_opens_matching_module():
    async def check(app, pilot):
        app.connected = True
        await pilot.press("1", "1", "enter")
        await pilot.pause()
        assert isinstance(app.screen, StatusScreen)

    run_app_test(check)


def test_settings_open_without_league_and_save_live(monkeypatch):
    saved = []
    monkeypatch.setattr(
        app_module,
        "save_config",
        lambda config: saved.append(config.copy()),
    )

    async def check(app, pilot):
        assert not app.connected
        app.config.setdefault("lobby_reveal", {})["provider"] = "porofessor"
        await pilot.press("1", "8", "enter")
        await pilot.pause()

        assert isinstance(app.screen, SettingsScreen)
        provider = app.screen.query_one("#reveal-provider", Select)
        assert provider.value == "porofessor"
        assert provider.region.height == 3
        assert "Porofessor" in app.export_screenshot()
        auto_accept = app.screen.query_one("#auto-accept-delay", DelayStepper)
        instalock = app.screen.query_one("#instalock-delay", DelayStepper)
        autoban = app.screen.query_one("#autoban-delay", DelayStepper)
        auto_accept.value = 0.4
        instalock.value = 0.8
        autoban.value = 1.2
        app.screen.query_one("#reveal-provider", Select).value = "opgg"

        app.screen.query_one("#submit", Button).focus()
        await pilot.press("enter")
        await pilot.pause()

        assert len(app.screen_stack) == 1
        assert app.config["lobby_reveal"]["provider"] == "opgg"
        assert app.config["auto_accept"]["delay_seconds"] == 0.4
        assert app.config["instalock"]["delay_seconds"] == 0.8
        assert app.config["autoban"]["delay_seconds"] == 1.2
        assert saved

    run_app_test(check, size=(80, 20))


def test_settings_steppers_clamp_and_reset_defaults():
    async def check(app, pilot):
        await pilot.press("1", "8", "enter")
        await pilot.pause()

        auto_accept = app.screen.query_one("#auto-accept-delay", DelayStepper)
        auto_accept.value = 2.0
        auto_accept.focus()
        await pilot.press("right")
        assert auto_accept.value == 2.0
        await pilot.press("home")
        assert auto_accept.value == 0.0
        await pilot.press("right")
        assert auto_accept.value == 0.1
        await pilot.click(auto_accept, offset=(12, 0))
        assert auto_accept.value == 0.2
        await pilot.click(auto_accept, offset=(1, 0))
        assert auto_accept.value == 0.1

        app.screen.query_one("#reset", Button).focus()
        await pilot.press("enter")
        assert auto_accept.value == 0.0
        assert app.screen.query_one("#instalock-delay", DelayStepper).value == 0.3
        assert app.screen.query_one("#autoban-delay", DelayStepper).value == 0.3
        assert app.screen.query_one("#reveal-provider", Select).value == "porofessor"
        assert app.screen.query_one(".dialog").region.bottom <= 20

    run_app_test(check, size=(80, 20))


def test_numeric_shortcut_does_not_also_run_list_selection():
    async def check(app, pilot):
        app.connected = True
        activated = []
        app.activate_feature = activated.append
        app.select_feature(11)

        await pilot.press("1", "1", "enter")
        await pilot.pause()

        assert activated == [11]

    run_app_test(check)


def test_background_screen_opens_before_skins_finish_loading():
    async def check(app, pilot):
        app.connected = True
        action = {}

        def capture_action(
            description,
            worker,
            success_message,
            on_success=None,
            on_error=None,
        ):
            action.update(
                description=description,
                worker=worker,
                success_message=success_message,
                on_success=on_success,
                on_error=on_error,
            )

        app.run_feature_action = capture_action
        await pilot.press("8", "enter")
        await pilot.pause()

        assert isinstance(app.screen, SearchScreen)
        assert "Loading skins" in str(
            app.screen.query_one("#search-status", Static).render()
        )
        assert action["description"] == "Loading skins"

        action["on_success"](
            [{"champion": "Ahri", "name": "Default", "id": "103000"}]
        )
        await pilot.pause()
        assert app.screen.query_one("#search-results").option_count == 1
        assert str(app.screen.query_one("#search-status", Static).render()) == ""

    run_app_test(check)


def test_local_configuration_and_confirmation_screens_mount():
    async def check(app, pilot):
        app.connected = True
        for number in (4, 5, 6, 7, 9, 10, 11, 13):
            await pilot.press(*str(number), "enter")
            await pilot.pause()
            assert len(app.screen_stack) == 2
            await pilot.press("escape")
            await pilot.pause()
            assert len(app.screen_stack) == 1

    run_app_test(check)


def test_search_can_be_completed_from_the_keyboard():
    async def check(app, pilot):
        await pilot.press("/")
        await pilot.press(*"status")
        await pilot.press("enter")
        await pilot.pause()
        assert len(app.screen_stack) == 1
        assert app.selected_feature_number == 11

    run_app_test(check)


def test_invalid_icon_is_kept_in_form_with_inline_error():
    async def check(app, pilot):
        app.connected = True
        await pilot.press("6", "enter")
        await pilot.press("0", "enter")
        await pilot.pause()
        assert len(app.screen_stack) == 2
        assert app.screen.query_one("#field-icon", Input).value == "0"
        assert "positive" in str(app.screen.query_one("#form-error", Static).render())

    run_app_test(check)


def test_icon_and_riot_id_fields_use_visible_inputs():
    async def check(app, pilot):
        app.connected = True

        await pilot.press("6", "enter")
        await pilot.press("2", "9")
        profile_icon = app.screen.query_one("#field-icon", Input)
        assert profile_icon.value == "29"
        assert not profile_icon.has_class("-textual-compact")
        assert profile_icon.region.height == 3

        await pilot.press("escape")
        await pilot.press("7", "enter")
        await pilot.press("4", "2")
        client_icon = app.screen.query_one("#field-icon", Input)
        assert client_icon.value == "42"
        assert client_icon.region.height == 3

        await pilot.press("escape")
        await pilot.press("9", "enter")
        await pilot.press(*"A" * 20)
        await pilot.press("down")
        await pilot.press(*"B" * 10)
        name = app.screen.query_one("#field-name", Input)
        tag = app.screen.query_one("#field-tag", Input)
        assert name.value == "A" * 16
        assert tag.value == "B" * 5
        assert name.max_length == 16
        assert tag.max_length == 5
        assert name.region.height == 3
        assert tag.region.height == 3

    run_app_test(check, size=(80, 20))


@pytest.mark.parametrize("queue_id", [450, 1090, 1100, 1130, 1160])
def test_positionless_queue_configuration_hides_position_fields_on_open(queue_id):
    async def check(app, pilot):
        app.connected = True
        app.ragequeue.queue_id = queue_id
        await pilot.press("4", "enter")
        await pilot.pause()
        assert app.screen.has_class("positionless-selected")

    run_app_test(check)


def test_ragequeue_lists_standard_tft_modes():
    async def check(app, pilot):
        app.connected = True
        await pilot.press("4", "enter")
        await pilot.pause()

        assert {
            ("TFT Normal", 1090),
            ("TFT Ranked", 1100),
            ("TFT Hyper Roll", 1130),
            ("TFT Double Up", 1160),
        }.issubset(set(app.screen.queue_options))

    run_app_test(check)


def test_compact_terminal_uses_single_pane_layout():
    async def check(app, _pilot):
        assert app.has_class("compact")
        assert app.query_one("#module-panel").region.width == 80

    run_app_test(check, size=(80, 24))


@pytest.mark.parametrize(
    ("size", "two_columns", "spaced"),
    [
        ((120, 40), False, True),
        ((120, 34), False, True),
        ((120, 33), False, False),
        ((120, 32), False, False),
        ((120, 30), False, False),
        ((120, 29), True, True),
        ((86, 30), False, False),
        ((85, 40), True, True),
        ((80, 24), True, True),
        ((80, 20), True, True),
        ((80, 19), True, False),
        ((72, 19), True, False),
        ((71, 30), False, False),
    ],
)
def test_every_module_is_visible_without_scrolling(size, two_columns, spaced):
    async def check(app, pilot):
        menu = app.query_one(FeatureList)
        assert menu.size.height == size[1] - MENU_CHROME_ROWS - FOOTER_ROWS
        assert menu.two_columns is two_columns
        assert menu.has_class("spaced") is spaced
        assert app.query_one("#detail-panel").display is not (
            two_columns or size[0] <= 85
        )

        # Typing a shortcut must not shrink the menu either.
        for keys in ((), ("1",)):
            await pilot.press(*keys)
            await pilot.pause()
            assert menu.max_scroll_y == 0
            for item in app.query(FeatureItem):
                assert item.region.height == 1
                assert menu.region.contains_region(item.region)

    run_app_test(check, size=size)


@pytest.mark.parametrize("size", [(120, 30), (80, 21), (72, 21)])
def test_module_names_and_longest_states_share_one_row(size):
    async def check(app, pilot):
        state = app.query_one("#state-4")
        state.update("Normal Draft Pick")
        await pilot.pause()
        row = app.query_one("#feature-4", FeatureItem)
        name = row.query_one(".feature-name")
        assert name.region.y == state.region.y == row.region.y
        assert name.region.right <= state.region.x
        assert state.content_size.width >= len("Normal Draft Pick")
        assert row.region.contains_region(state.region)

        # Highlighting a row must not shift its state sideways.
        right_edge = state.region.right
        app.select_feature(4)
        await pilot.pause()
        assert state.region.right == right_edge

    run_app_test(check, size=size)


def test_two_column_navigation_stays_in_column_and_switches_sideways():
    async def check(app, pilot):
        async def press(*keys):
            await pilot.press(*keys)
            await pilot.pause()
            return app.selected_feature_number

        assert await press("left") == 1
        assert await press("right") == 12
        assert await press("right") == 12
        assert await press("up") == 12
        assert await press("down", "down") == 14
        assert await press("left") == 3
        assert await press(*["down"] * 10) == 11
        assert await press("l") == 19
        assert await press("down") == 19
        assert await press("k") == 18
        assert await press("h") == 8

    run_app_test(check, size=(80, 19))


def test_single_column_navigation_crosses_categories_and_ignores_sideways():
    async def check(app, pilot):
        app.select_feature(11)
        await pilot.press("down")
        await pilot.pause()
        assert app.selected_feature_number == 12
        await pilot.press("left", "right", "h", "l")
        await pilot.pause()
        assert app.selected_feature_number == 12

    run_app_test(check)


def test_right_column_modules_can_be_clicked():
    async def check(app, pilot):
        activated = []
        app.activate_feature = activated.append
        assert await pilot.click("#feature-19")
        await pilot.pause()
        assert app.selected_feature_number == 19
        assert activated == [19]

    run_app_test(check, size=(80, 21))


def test_resizing_changes_columns_and_keeps_the_selection():
    async def check(app, pilot):
        menu = app.query_one(FeatureList)
        app.select_feature(17)
        for size, two_columns in (
            ((80, 21), True),
            ((120, 40), False),
            ((120, 24), True),
            ((120, 30), False),
        ):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            assert menu.two_columns is two_columns
            assert app.selected_feature_number == 17
            assert menu.max_scroll_y == 0
            right = app.query_one("#feature-12").region.x
            left = app.query_one("#feature-1").region.x
            assert (right > left) is two_columns
            assert app.query_one("#detail-panel").display is not two_columns

    run_app_test(check)


def test_resizing_behind_a_dialog_updates_the_menu():
    async def check(app, pilot):
        menu = app.query_one(FeatureList)
        app.open_help()
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        await pilot.resize_terminal(80, 21)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert menu.two_columns
        assert menu.max_scroll_y == 0

    run_app_test(check)


@pytest.fixture
def saved_sections(monkeypatch):
    saved = []
    monkeypatch.setattr(
        app_module,
        "save_config",
        lambda config: saved.append(list(config["interface"]["collapsed_sections"])),
    )
    return saved


def section(app, category):
    return next(item for item in app.query(CategoryItem) if item.category == category)


def section_button(app, category):
    return str(section(app, category).query_one(".category-toggle", Static).render())


def visible_modules(app):
    return [item.feature.number for item in app.query(FeatureItem) if item.display]


@pytest.mark.parametrize("size", [(120, 40), (120, 30), (80, 24), (80, 21)])
@pytest.mark.parametrize("category", CATEGORIES)
def test_section_button_collapses_and_expands(saved_sections, size, category):
    async def check(app, pilot):
        activated = []
        toggled = []
        app.activate_feature = activated.append
        app.toggle_feature = toggled.append
        menu = app.query_one(FeatureList)
        assert section_button(app, category) == EXPANDED_ARROW

        button = section(app, category).query_one(".category-toggle")
        label = section(app, category).query_one(".category-label")
        assert button.region.width == 1
        assert button.region.x == label.region.right + 1  # right beside the name
        assert section(app, category).content_region.contains_region(button.region)

        await pilot.click(button)
        await pilot.pause()
        hidden = {
            item.feature.number
            for item in app.query(FeatureItem)
            if item.category == category
        }
        assert section_button(app, category) == COLLAPSED_ARROW
        assert visible_modules(app) == [n for n in range(1, 20) if n not in hidden]
        assert saved_sections == [[category]]
        for item in menu.children:
            if item.display:
                assert item.region.height == 1
                assert menu.region.contains_region(item.region)

        await pilot.click(section(app, category).query_one(".category-label"))
        await pilot.pause()
        assert section_button(app, category) == EXPANDED_ARROW
        assert visible_modules(app) == list(range(1, 20))
        assert saved_sections == [[category], []]
        assert activated == toggled == []

    run_app_test(check, size=size)


def test_collapsing_another_section_keeps_the_selection(saved_sections):
    async def check(app, pilot):
        app.select_feature(6)
        await pilot.pause()
        await pilot.click(section(app, "AUTOMATION"))
        await pilot.pause()
        assert app.query_one(FeatureList).highlighted_child.id == "feature-6"
        assert app.selected_feature_number == 6

    run_app_test(check)


@pytest.mark.parametrize("size", [(120, 30), (80, 21)])
def test_collapsed_section_works_from_the_keyboard(saved_sections, size):
    async def check(app, pilot):
        app.connected = True
        toggled = []
        activated = []
        app.toggle_feature = toggled.append
        app.activate_feature = activated.append
        menu = app.query_one(FeatureList)
        app.select_feature(2)

        for expand in ("space", "enter", "c"):
            await pilot.press("c")
            await pilot.pause()
            # The highlight moves to the heading, never to a hidden module.
            assert menu.highlighted_child is section(app, "AUTOMATION")
            assert visible_modules(app) == list(range(6, 20))

            await pilot.press("up")
            await pilot.pause()
            assert menu.highlighted_child is section(app, "AUTOMATION")
            await pilot.press("down")
            await pilot.pause()
            assert menu.highlighted_child.id == "feature-6"
            await pilot.press("up")
            await pilot.pause()

            await pilot.press(expand)
            await pilot.pause()
            assert visible_modules(app) == list(range(1, 20))
            assert menu.highlighted_child.id == "feature-1"
            assert app.selected_feature_number == 1

        # Expanding with space or enter must not toggle or open a module.
        assert toggled == activated == []
        await pilot.press("space")
        assert toggled == [1]

    run_app_test(check, size=size)


def test_every_section_can_be_collapsed_and_navigated(saved_sections):
    async def check(app, pilot):
        menu = app.query_one(FeatureList)
        for category in CATEGORIES:
            app.set_section_collapsed(category, True)
        await pilot.pause()
        assert visible_modules(app) == []

        async def press(key):
            await pilot.press(key)
            await pilot.pause()
            return menu.highlighted_child.category

        assert menu.highlighted_child.category == "AUTOMATION"
        assert await press("right") == "GAME TOOLS"
        assert await press("down") == "SOCIAL"
        assert await press("down") == "SETTINGS"
        assert await press("down") == "SETTINGS"
        assert await press("left") == "CUSTOMIZATION"
        assert await press("enter") == "CUSTOMIZATION"
        assert menu.highlighted_child.id == "feature-6"
        assert saved_sections[-1] == [c for c in CATEGORIES if c != "CUSTOMIZATION"]

    run_app_test(check, size=(80, 20))


def test_number_shortcuts_open_modules_in_collapsed_sections(saved_sections):
    async def check(app, pilot):
        app.connected = True
        toggled = []
        activated = []
        app.toggle_feature = toggled.append
        app.activate_feature = activated.append

        await pilot.press("6", "enter")
        await pilot.pause()
        assert activated == [6]
        assert section_button(app, "CUSTOMIZATION") == COLLAPSED_ARROW
        heading = section(app, "CUSTOMIZATION")
        assert app.query_one(FeatureList).highlighted_child is heading
        assert saved_sections == []

        # Space now acts on the heading, not on the module just opened.
        await pilot.press("space")
        await pilot.pause()
        assert toggled == []
        assert section_button(app, "CUSTOMIZATION") == EXPANDED_ARROW

    run_app_test(check, collapsed=["CUSTOMIZATION"])


def test_search_expands_the_section_of_the_chosen_module(saved_sections):
    async def check(app, pilot):
        await pilot.press("/")
        await pilot.pause()
        assert isinstance(app.screen, SearchScreen)
        await pilot.press(*"badges")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        if isinstance(app.screen, SearchScreen):
            await pilot.press("enter")
            await pilot.pause()
        assert len(app.screen_stack) == 1
        assert app.query_one(FeatureList).highlighted_child.id == "feature-10"
        assert section_button(app, "CUSTOMIZATION") == EXPANDED_ARROW
        assert section_button(app, "SOCIAL") == COLLAPSED_ARROW
        assert saved_sections == [["SOCIAL"]]

    run_app_test(check, collapsed=["CUSTOMIZATION", "SOCIAL"])


def test_collapsed_sections_are_restored_on_startup(saved_sections):
    async def check(app, pilot):
        menu = app.query_one(FeatureList)
        assert section_button(app, "AUTOMATION") == COLLAPSED_ARROW
        assert section_button(app, "SOCIAL") == COLLAPSED_ARROW
        assert section_button(app, "SETTINGS") == EXPANDED_ARROW
        assert visible_modules(app) == [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 18, 19]
        assert menu.highlighted_child is section(app, "AUTOMATION")

        # Nothing hidden can be toggled before the first key press either.
        toggled = []
        app.connected = True
        app.toggle_feature = toggled.append
        await pilot.press("space")
        await pilot.pause()
        assert toggled == []
        assert menu.highlighted_child.id == "feature-1"
        assert saved_sections == [["SOCIAL"]]

    run_app_test(check, collapsed=["AUTOMATION", "SOCIAL", "REMOVED SECTION"])


@pytest.mark.parametrize("value", [None, "AUTOMATION", {"AUTOMATION": True}, [3, None, []]])
def test_invalid_collapsed_sections_are_ignored(value):
    async def check(app, _pilot):
        assert visible_modules(app) == list(range(1, 20))

    run_app_test(check, collapsed=value)


def test_collapsed_sections_survive_resizing_and_saving_settings(saved_sections):
    async def check(app, pilot):
        menu = app.query_one(FeatureList)
        await pilot.press("c")
        for size in ((80, 21), (120, 30), (120, 40)):
            await pilot.resize_terminal(*size)
            await pilot.pause()
            assert menu.highlighted_child is section(app, "AUTOMATION")
            assert visible_modules(app) == list(range(6, 20))
            assert menu.max_scroll_y == 0

        await pilot.press("1", "8", "enter")
        await pilot.pause()
        app.screen.query_one("#show-footer", ToggleSwitch).value = False
        app.screen.query_one("#submit", Button).focus()
        await pilot.press("enter")
        await pilot.pause()
        assert app.config["interface"] == {
            "show_footer": False,
            "collapsed_sections": ["AUTOMATION"],
        }

    run_app_test(check)


@pytest.mark.parametrize("size", [(80, 16), (60, 20)])
def test_tiny_terminals_scroll_to_the_selected_module(size):
    async def check(app, pilot):
        menu = app.query_one(FeatureList)
        assert menu.max_scroll_y > 0
        for number in (11, 17, 1):
            app.select_feature(number)
            await pilot.pause()
            item = app.query_one(f"#feature-{number}")
            assert menu.region.contains_region(item.region)

    run_app_test(check, size=size)


def test_activity_panel_is_removed_and_automation_uses_notifications():
    async def check(app, _pilot):
        assert not app.query("#activity-panel, #activity-log")
        app.config["notifications"] = {"info": True, "warning": True, "error": True}
        app.notify = Mock()
        app.receive_automation_event("success", "Locked Lux")
        app.notify.assert_called_once_with("Locked Lux", severity="information")
        app.receive_automation_event("success", "Locked Lux")
        assert app.notify.call_count == 1
        app.receive_automation_event("error", "Pick failed")
        app.notify.assert_called_with("Pick failed", severity="error")

    run_app_test(check)


def test_notifications_can_be_disabled_per_level():
    async def check(app, _pilot):
        app.notify = Mock()
        app.config["notifications"] = {"info": False, "warning": True, "error": True}
        app.receive_automation_event("success", "Locked Lux")
        app.notify.assert_not_called()
        app.receive_automation_event("warning", "Careful")
        app.notify.assert_called_once_with("Careful", severity="warning")

    run_app_test(check)


def test_update_available_shows_notice_and_u_opens_release(monkeypatch):
    opened = []
    monkeypatch.setattr(app_module.webbrowser, "open", opened.append)

    async def check(app, pilot):
        app.notify = Mock()
        # The header always shows the running version.
        assert str(app.query_one("#version", Static).render()) == f"v{app_module.__version__}"
        await pilot.press("u")
        assert opened == []

        app.update_available("9.0.0", "https://example.test/release")
        await pilot.pause()
        assert app.notify.call_count == 1
        assert "v9.0.0" in app.notify.call_args.args[0]
        assert "v9.0.0" in str(app.query_one("#version", Static).render())

        await pilot.press("u")
        assert opened == ["https://example.test/release"]

    run_app_test(check)


def test_settings_save_notification_toggles(monkeypatch):
    monkeypatch.setattr(app_module, "save_config", lambda _: None)

    async def check(app, pilot):
        app.config["notifications"] = {"info": True, "warning": True, "error": True}
        await pilot.press("1", "8", "enter")
        await pilot.pause()
        app.screen.query_one("#notify-info", ToggleSwitch).value = False
        app.screen.query_one("#notify-error", ToggleSwitch).value = False
        app.screen.query_one("#check-updates", ToggleSwitch).value = False
        app.screen.query_one("#submit", Button).focus()
        await pilot.press("enter")
        await pilot.pause()

        assert app.config["notifications"] == {
            "info": False,
            "warning": True,
            "error": False,
        }
        assert app.config["updates"]["check_on_startup"] is False

    run_app_test(check, size=(80, 34))


def test_settings_hide_and_restore_the_footer(monkeypatch):
    saved = []
    monkeypatch.setattr(
        app_module,
        "save_config",
        lambda config: saved.append(config["interface"]["show_footer"]),
    )

    async def check(app, pilot):
        async def save(change):
            await pilot.press("1", "8", "enter")
            await pilot.pause()
            change()
            app.screen.query_one("#submit", Button).focus()
            await pilot.press("enter")
            await pilot.pause()

        def switch():
            return app.screen.query_one("#show-footer", ToggleSwitch)

        keybar = app.query_one("#keybar")
        app.config["interface"] = {"show_footer": True}
        app.update_layout(app.size)
        assert keybar.display

        def hide():
            assert switch().value is True
            switch().value = False

        await save(hide)
        assert saved == [False]
        assert not keybar.display

        def reset():
            assert switch().value is False
            app.screen.query_one("#reset", Button).press()

        await pilot.press("1", "8", "enter")
        await pilot.pause()
        reset()
        await pilot.pause()
        assert switch().value is True
        app.screen.query_one("#submit", Button).focus()
        await pilot.press("enter")
        await pilot.pause()
        assert saved == [False, True]
        assert keybar.display

    run_app_test(check)


@pytest.mark.parametrize(
    ("size", "two_columns"),
    [((120, 32), False), ((120, 29), False), ((120, 28), True), ((80, 18), True)],
)
def test_hidden_footer_gives_its_space_to_the_menu(size, two_columns):
    async def check(app, pilot):
        app.config["interface"] = {"show_footer": False}
        app.update_layout(app.size)
        await pilot.pause()
        menu = app.query_one(FeatureList)
        assert menu.size.height == size[1] - MENU_CHROME_ROWS
        assert menu.two_columns is two_columns
        assert menu.max_scroll_y == 0

        # The shortcut is still shown, and fits without making the menu scroll.
        await pilot.press("1", "3")
        await pilot.pause()
        shortcut = app.query_one("#shortcut-bar", Static)
        assert shortcut.region.height == 1
        assert shortcut.region.bottom == size[1]
        assert "Restart Client UX" in str(shortcut.render())
        assert menu.max_scroll_y == 0
        for item in app.query(FeatureItem):
            assert menu.region.contains_region(item.region)

    run_app_test(check, size=size)


class FakeClient:
    """League Client whose account takes a few requests to become available."""

    def __init__(self, *accounts):
        self.accounts = list(accounts)
        self.summoner_requests = 0

    def lcu_request(self, _method, endpoint, _body):
        if endpoint == "/riotclient/region-locale":
            return Mock(status_code=200, json=lambda: {"webRegion": "euw"})
        assert endpoint == "/lol-summoner/v1/current-summoner"
        self.summoner_requests += 1
        account = self.accounts.pop(0) if len(self.accounts) > 1 else self.accounts[0]
        if isinstance(account, Exception):
            raise account
        if account is None:
            return Mock(status_code=404)
        return Mock(status_code=200, json=lambda: account)


def test_account_name_appears_once_a_reopened_client_signs_in(monkeypatch):
    first = FakeClient({"gameName": "Player", "tagLine": "ONE"})
    reopened = FakeClient(
        None,
        ConnectionError("still starting"),
        {"gameName": "", "tagLine": ""},
        {"gameName": "Player", "tagLine": "TWO"},
    )
    clients = {"1": first, "2": reopened}
    current = {"port": "1"}
    monkeypatch.setattr(app_module, "CONNECTION_POLL_SECONDS", 0.01)
    monkeypatch.setattr(
        app_module,
        "find_league_client_credentials",
        lambda: (current["port"], "token") if current["port"] else (None, None),
    )
    monkeypatch.setattr(app_module, "Rengar", lambda: clients[current["port"]])
    monkeypatch.setattr(
        app_module, "Chat", lambda _api: Mock(return_state=lambda: "LIVE")
    )

    async def check(app, pilot):
        app._monitors_started = True  # only the connection loop is under test
        shown = []
        original = app.show_account
        app.show_account = lambda text: (shown.append(text), original(text))

        async def wait_for(text):
            for _ in range(200):
                await pilot.pause(0.01)
                if str(app.query_one("#connection", Static).render()) == text:
                    return
            raise AssertionError(f"{text!r} never shown, saw {shown}")

        worker = app.run_worker(app.connection_loop, thread=True)
        try:
            await wait_for("Player#ONE  EUW")
            current["port"] = None
            await wait_for("League Client not detected")
            current["port"] = "2"
            await wait_for("Player#TWO  EUW")

            # Once the name is known, the client is left alone.
            assert reopened.summoner_requests == 4
            await pilot.pause(0.1)
            assert reopened.summoner_requests == 4
            assert first.summoner_requests == 1
            assert shown == [
                "Player#ONE  EUW",
                "League Client connected",
                "Player#TWO  EUW",
            ]
        finally:
            app._stopping = True
            await worker.wait()

    run_app_test(check)


@pytest.mark.parametrize("account_ready", [True, False])
def test_chat_becomes_available_after_failing_at_startup(monkeypatch, account_ready):
    # Chat must recover whether or not the account name is known yet.
    account = {"gameName": "Player", "tagLine": "ONE"} if account_ready else None
    clients = {"1": FakeClient(account), "2": FakeClient(account)}
    current = {"port": "1"}
    failures = {"1": 3, "2": 2}
    attempts = {"1": 0, "2": 0}

    class FakeChat:
        def __init__(self, api):
            self.port = next(port for port, client in clients.items() if client is api)
            attempts[self.port] += 1
            if attempts[self.port] <= failures[self.port]:
                raise RuntimeError("Could not read chat state (HTTP 404)")

        def return_state(self):
            return "OFFLINE"

    monkeypatch.setattr(app_module, "CONNECTION_POLL_SECONDS", 0.01)
    monkeypatch.setattr(
        app_module,
        "find_league_client_credentials",
        lambda: (current["port"], "token") if current["port"] else (None, None),
    )
    monkeypatch.setattr(app_module, "Rengar", lambda: clients[current["port"]])
    monkeypatch.setattr(app_module, "Chat", FakeChat)

    async def check(app, pilot):
        app._monitors_started = True  # only the connection loop is under test
        activity = []
        app.add_activity = lambda level, message: activity.append((level, message))

        async def wait_for(condition):
            for _ in range(200):
                await pilot.pause(0.01)
                if condition():
                    return
            raise AssertionError(f"timed out, attempts {attempts}")

        def chat_state():
            return str(app.query_one("#state-16", Static).render())

        worker = app.run_worker(app.connection_loop, thread=True)
        try:
            await wait_for(lambda: chat_state() == "OFFLINE")
            assert app.chat.port == "1"
            assert attempts["1"] == 4

            # Once chat works it is left alone, and failed retries stay quiet.
            await pilot.pause(0.1)
            assert attempts["1"] == 4
            warnings = [entry for entry in activity if entry[0] == "warning"]
            assert len(warnings) == 1
            assert "Chat status unavailable" in warnings[0][1]

            current["port"] = None
            await wait_for(lambda: not app.connected)
            assert app.chat is None
            assert chat_state() == ""
            await pilot.pause(0.05)
            assert attempts == {"1": 4, "2": 0}

            current["port"] = "2"
            await wait_for(lambda: chat_state() == "OFFLINE")
            assert app.chat.port == "2"
            assert attempts == {"1": 4, "2": 3}
        finally:
            app._stopping = True
            await worker.wait()

    run_app_test(check)


def test_instalock_configures_and_disables_optional_fallback(monkeypatch):
    import InstalockAutoban as automation_module
    monkeypatch.setattr(automation_module, "save_config", lambda _: None)

    async def check(app, pilot):
        app.connected = True
        automation = app.champion_automation
        automation.champ_dict = {"ahri": 103, "lux": 99}
        automation.instalock_champion = "Ahri"
        automation.fallback_champion = None
        automation.update_champion_list = lambda: ["ahri", "lux"]
        await pilot.press("2", "enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, InstalockScreen)
        assert app.screen.query_one("#main-champion", Input).value == "Ahri"
        assert app.screen.query_one("#fallback-champion", Input).value == ""
        app.screen.query_one("#fallback-champion", Input).value = "lu"
        await pilot.pause()
        assert "Lux" in str(app.screen.query_one("#fallback-champion-match", Static).render())
        await pilot.click("#submit")
        await pilot.pause()
        assert automation.fallback_champion == "Lux"
        assert automation.instalock_enabled
        assert "Lux" in app.query_one("#live-panel", LivePanel).plain_text()
        app.open_champion_search("instalock")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.screen.query_one("#fallback-champion", Input).value == "Lux"
        app.screen.query_one("#fallback-champion", Input).value = ""
        await pilot.click("#submit")
        await pilot.pause()
        assert automation.fallback_champion is None

    run_app_test(check)


def test_autoban_uses_the_same_champion_field_as_instalock(monkeypatch):
    import InstalockAutoban as automation_module
    monkeypatch.setattr(automation_module, "save_config", lambda _: None)

    async def check(app, pilot):
        app.connected = True
        automation = app.champion_automation
        automation.champ_dict = {"ahri": 103, "lux": 99}
        automation.auto_ban_champion = "Ahri"
        automation.auto_ban_enabled = False
        automation.update_champion_list = lambda: ["ahri", "lux"]
        await pilot.press("3", "enter")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert isinstance(app.screen, AutoBanScreen)
        champion = app.screen.query_one("#autoban-champion", Input)
        assert champion.value == "Ahri"
        champion.value = "zz"
        await pilot.click("#submit")
        await pilot.pause()
        assert isinstance(app.screen, AutoBanScreen)
        assert "No champion matches" in str(app.screen.query_one("#form-error", Static).render())

        champion.value = "lux"
        # Buttons ignore a second click during their press animation.
        await pilot.pause(0.3)
        await pilot.click("#submit")
        # The dialog closes first, and only then starts the save worker.
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert automation.auto_ban_champion == "Lux"
        assert automation.auto_ban_enabled
        assert "Lux" in app.query_one("#live-panel", LivePanel).plain_text()

    run_app_test(check)


def test_instalock_cancel_and_keyboard_navigation_in_short_terminal():
    async def check(app, pilot):
        original = app.champion_automation.fallback_champion
        app.push_screen(InstalockScreen(["Ahri", "Lux"], "Ahri", None), app.save_instalock)
        await pilot.pause()
        assert app.screen.query_one("#main-champion", Input).has_focus
        await pilot.press("down")
        assert app.screen.query_one("#fallback-champion", Input).has_focus
        await pilot.press(*"lu")
        await pilot.press("down", "right")
        assert app.screen.query_one("#submit", Button).has_focus
        assert app.screen.query_one("#submit").region.bottom <= 20
        await pilot.press("escape")
        assert app.champion_automation.fallback_champion == original

    run_app_test(check, size=(80, 20))


def test_ragequeue_arrows_move_focus_without_opening_dropdowns():
    async def check(app, pilot):
        app.connected = True
        await pilot.press("4", "enter")
        await pilot.pause()

        queue = app.screen.query_one("#queue", Select)
        first_position = app.screen.query_one("#first-position", Select)
        assert queue.has_focus

        await pilot.press("up")
        await pilot.pause()
        assert queue.has_focus

        await pilot.press("down")
        await pilot.pause()
        assert not queue.expanded
        assert first_position.has_focus

        await pilot.press("enter")
        await pilot.pause()
        assert first_position.expanded

    run_app_test(check)


def test_search_query_remains_visible_while_filtering():
    async def check(app, pilot):
        await pilot.press("/")
        await pilot.press(*"status")
        await pilot.pause()

        search_input = app.screen.query_one("#search-input", Input)
        assert search_input.value == "status"
        assert not search_input.has_class("-textual-compact")
        assert search_input.region.height == 3

    run_app_test(check)


def test_confirmation_buttons_support_arrow_navigation_in_short_terminal():
    async def check(app, pilot):
        app.connected = True
        await pilot.press("1", "3", "enter")
        await pilot.pause()

        cancel = app.screen.query_one("#cancel", Button)
        confirm = app.screen.query_one("#confirm", Button)
        assert cancel.has_focus

        await pilot.press("right")
        assert confirm.has_focus
        await pilot.press("left")
        assert cancel.has_focus
        assert app.screen.query_one(".dialog").region.bottom <= 20

    run_app_test(check, size=(80, 20))


def test_ragequeue_actions_remain_reachable_in_short_terminal():
    async def check(app, pilot):
        app.connected = True
        await pilot.press("4", "enter")
        await pilot.pause()

        await pilot.press("down", "down", "down")
        cancel = app.screen.query_one("#cancel", Button)
        submit = app.screen.query_one("#submit", Button)
        assert cancel.has_focus

        await pilot.press("right")
        assert submit.has_focus
        assert submit.region.bottom <= 20
        assert app.screen.query_one(".dialog").region.bottom <= 20

        await pilot.press("up")
        assert app.screen.query_one("#second-position", Select).has_focus

    run_app_test(check, size=(80, 20))


def test_help_module_and_question_mark_open_help_without_league():
    async def check(app, pilot):
        assert not app.connected
        await pilot.press("1", "9", "enter")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        assert len(app.screen.query(".help-entry")) == 20  # 19 modules + keyboard
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1

        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)

    run_app_test(check)


def test_live_panel_waits_for_client_and_lists_only_active_automations():
    async def check(app, _pilot):
        app.auto_accept.auto_accept_enabled = True
        app.champion_automation.instalock_enabled = False
        app.refresh_feature_states()
        text = app.query_one("#live-panel", LivePanel).plain_text()
        assert "WAITING FOR LEAGUE CLIENT" in text
        assert "Auto Accept" in text
        assert "Instalock" not in text
        assert "OFF" not in text

        app.auto_accept.auto_accept_enabled = False
        app.refresh_feature_states()
        text = app.query_one("#live-panel", LivePanel).plain_text()
        assert "Auto Accept" not in text

    run_app_test(check)


def test_live_panel_renders_client_snapshots_and_ignores_stale_ones():
    async def check(app, pilot):
        champ_select = ClientSnapshot(
            True,
            "ChampSelect",
            champ_select=ChampSelectView(
                "pick",
                None,
                (TeamMember(1, "MID", "Player One#BR1", "Ahri", "locked", True),),
            ),
        )
        app.apply_client_snapshot(champ_select)
        assert app.client_snapshot.connected is False

        app.connected = True
        app.apply_client_snapshot(champ_select)
        await pilot.pause()
        text = app.query_one("#live-panel", LivePanel).plain_text()
        assert "CHAMP SELECT" in text
        assert "Player One#BR1" in text
        assert "Ahri" in text

        app.apply_client_snapshot(
            ClientSnapshot(True, "Lobby", home=HomeView(riot_id="me#BR1", level=30))
        )
        text = app.query_one("#live-panel", LivePanel).plain_text()
        assert "IN LOBBY" in text
        assert "Level 30" in text

    run_app_test(check)



def test_auto_role_swap_dialog_saves_preferences(monkeypatch):
    import AutoRoleSwap as role_swap_module

    monkeypatch.setattr(role_swap_module, "save_config", lambda _config: None)

    async def check(app, pilot):
        app.connected = True
        def run_feature_action(_description, action, _message):
            action()
            app.refresh_feature_states()

        app.run_feature_action = run_feature_action
        # Start from no saved roles, whatever config.json holds.
        app.role_swap.preferences = []
        app.role_swap.enabled = False
        app.role_swap.retry_interval = 0
        await pilot.press("5", "enter")
        await pilot.pause()

        screen = app.screen
        assert screen.query_one("#role-1", Select).value == "MIDDLE"
        screen.query_one("#role-2", Select).value = "MIDDLE"
        screen.query_one("#submit", Button).press()
        await pilot.pause()
        assert app.screen is screen
        assert "only once" in str(screen.query_one("#form-error", Static).render())

        screen.query_one("#role-2", Select).value = "TOP"
        assert not screen.query("#retry-interval")  # the delay is in Configuration
        screen.query_one("#submit", Button).press()
        await pilot.pause()

        assert len(app.screen_stack) == 1
        assert app.role_swap.enabled
        assert app.role_swap.preferences == ["MIDDLE", "TOP"]
        assert app.role_swap.retry_interval == 0
        assert str(app.query_one("#state-5", Static).render()) == "MID > TOP"

        await pilot.press("5", "enter")
        await pilot.pause()
        assert app.screen.query_one("#role-2", Select).value == "TOP"
        await pilot.press("escape")
        await pilot.pause()

        app.select_feature(5)
        await pilot.press("space")
        await pilot.pause()
        assert not app.role_swap.enabled
        assert str(app.query_one("#state-5", Static).render()) == ""

    run_app_test(check)


def champ_select_snapshot(*members, unmatched=()):
    return ClientSnapshot(
        connected=True,
        champ_select=ChampSelectView("pick", None, tuple(members), tuple(unmatched)),
    )


@pytest.mark.parametrize("hidden_names", [False, True])
def test_clicking_a_champ_select_name_opens_the_profile(monkeypatch, hidden_names):
    opened = []
    monkeypatch.setattr(app_module.webbrowser, "open", opened.append)

    class RegionResponse:
        status_code = 200

        def json(self):
            return {"webRegion": "br"}

    async def check(app, pilot):
        app.connected = True
        app.config["lobby_reveal"] = {"provider": "opgg"}
        app.champion_automation.rengar.lcu_request = lambda *_args: RegionResponse()
        if hidden_names:
            # Ranked hides who is in which slot; names come from the chat.
            snapshot = champ_select_snapshot(
                TeamMember(1, "MID", None, "Ahri", "locked", True),
                unmatched=(TeamMember(None, "", "Jo O'Neil#BR1", None, "", False),),
            )
        else:
            snapshot = champ_select_snapshot(
                TeamMember(1, "MID", "Jo O'Neil#BR1", "Ahri", "locked", False),
            )
        app.apply_client_snapshot(snapshot)
        await pilot.pause()

        panel = app.query_one("#live-panel", LivePanel)
        row = next(
            y for y, line in enumerate(panel.plain_text(panel.size.width).splitlines())
            if "Jo O'Neil#BR1" in line
        )
        column = panel.plain_text(panel.size.width).splitlines()[row].index("Jo O'Neil")
        assert await pilot.click(panel, offset=(column + 1, row))
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert opened == ["https://op.gg/lol/summoners/br/Jo%20O%27Neil-BR1"]

    run_app_test(check)


def test_configuration_sets_the_role_swap_retry_delay(monkeypatch):
    saved = []
    monkeypatch.setattr(app_module, "save_config", lambda config: saved.append(config))

    async def check(app, pilot):
        app.role_swap.preferences = ["MIDDLE", "TOP"]
        app.role_swap.enabled = True
        app.role_swap.retry_interval = 0
        await pilot.press("1", "8", "enter")
        await pilot.pause()

        retry = app.screen.query_one("#role-swap-retry")
        assert str(retry.render()).strip() == "<  OFF   >"
        retry.focus()
        await pilot.press("right")
        assert retry.value == 5
        await pilot.press("end")
        assert retry.value == 30
        await pilot.press("left")
        assert retry.value == 29
        app.screen.query_one("#submit", Button).press()
        await pilot.pause()

        assert len(app.screen_stack) == 1
        assert app.role_swap.retry_interval == 29
        assert app.config["auto_role_swap"]["retry_interval_seconds"] == 29
        assert saved
        assert "asks again every 29s" in app.query_one("#live-panel", LivePanel).plain_text()

        # Reset turns retrying off.
        await pilot.press("1", "8", "enter")
        await pilot.pause()
        assert app.screen.query_one("#role-swap-retry").value == 29
        app.screen.query_one("#reset", Button).press()
        await pilot.pause()
        assert app.screen.query_one("#role-swap-retry").value == 0

    run_app_test(check)


def test_space_turns_modules_on_with_their_saved_settings(monkeypatch):
    import AutoRoleSwap as role_swap_module
    import InstalockAutoban as champion_module
    import RageQueue as ragequeue_module

    for module in (role_swap_module, champion_module, ragequeue_module):
        monkeypatch.setattr(module, "save_config", lambda _config: None)

    async def check(app, pilot):
        app.connected = True
        automation = app.champion_automation
        automation.instalock_enabled = False
        automation.instalock_champion = "Ahri"
        automation.auto_ban_enabled = False
        automation.auto_ban_champion = "Lux"
        app.ragequeue.enabled = False
        app.ragequeue.queue_id = 420
        app.ragequeue.first_position = "MIDDLE"
        app.ragequeue.second_position = "TOP"
        app.role_swap.enabled = False
        app.role_swap.preferences = ["JUNGLE", "MIDDLE"]

        for number in (2, 3, 4, 5):
            app.select_feature(number)
            await pilot.press("space")
            await pilot.pause()
            assert len(app.screen_stack) == 1, f"module {number} opened a dialog"

        assert automation.instalock_enabled and automation.instalock_champion == "Ahri"
        assert automation.auto_ban_enabled and automation.auto_ban_champion == "Lux"
        assert app.ragequeue.enabled
        assert (app.ragequeue.first_position, app.ragequeue.second_position) == ("MIDDLE", "TOP")
        assert app.role_swap.enabled and app.role_swap.preferences == ["JUNGLE", "MIDDLE"]
        assert str(app.query_one("#state-5", Static).render()) == "JGL > MID"

        # Space again turns each one off, keeping the saved settings.
        for number in (2, 3, 4, 5):
            app.select_feature(number)
            await pilot.press("space")
            await pilot.pause()
        assert not automation.instalock_enabled
        assert not automation.auto_ban_enabled
        assert not app.ragequeue.enabled
        assert not app.role_swap.enabled
        assert app.role_swap.preferences == ["JUNGLE", "MIDDLE"]

    run_app_test(check)


@pytest.mark.parametrize("number", [4, 5])
def test_space_opens_the_dialog_when_nothing_is_saved(monkeypatch, number):
    import AutoRoleSwap as role_swap_module
    import RageQueue as ragequeue_module

    for module in (role_swap_module, ragequeue_module):
        monkeypatch.setattr(module, "save_config", lambda _config: None)

    async def check(app, pilot):
        app.connected = True
        app.ragequeue.enabled = False
        app.ragequeue.queue_id = 420
        app.ragequeue.first_position = None
        app.ragequeue.second_position = None
        app.role_swap.enabled = False
        app.role_swap.preferences = []

        app.select_feature(number)
        await pilot.press("space")
        await pilot.pause()

        assert len(app.screen_stack) == 2
        assert not app.ragequeue.enabled
        assert not app.role_swap.enabled

    run_app_test(check)


def test_space_opens_the_autoban_dialog_when_no_champion_is_saved():
    async def check(app, pilot):
        app.connected = True
        app.champion_automation.auto_ban_enabled = False
        app.champion_automation.auto_ban_champion = "None"
        opened = []
        app.open_champion_search = opened.append

        app.select_feature(3)
        await pilot.press("space")
        await pilot.pause()

        assert opened == ["autoban"]
        assert not app.champion_automation.auto_ban_enabled

    run_app_test(check)


async def wait_for_workers(app, pilot):
    await app.workers.wait_for_complete()
    await pilot.pause()


def league_process_calls(monkeypatch, running, riot_client=()):
    calls = []
    monkeypatch.setattr(
        app_module,
        "find_league_processes",
        lambda include_riot_client=False: list(running)
        + (list(riot_client) if include_riot_client else []),
    )
    monkeypatch.setattr(
        app_module, "kill_league", lambda: calls.append("kill") or len(running)
    )
    monkeypatch.setattr(
        app_module, "start_league", lambda: calls.append("start") or len(running)
    )
    return calls


def test_kill_league_without_league_running_only_says_so(monkeypatch):
    calls = league_process_calls(monkeypatch, [])

    async def check(app, pilot):
        notices = []
        app.add_activity = lambda level, message: notices.append((level, message))
        await pilot.press("1", "4", "enter")
        await pilot.pause()

        assert len(app.screen_stack) == 1
        assert calls == []
        assert notices == [("info", "League and the Riot Client are not running")]

    run_app_test(check)


@pytest.mark.parametrize("confirm", [True, False])
def test_kill_league_asks_first_and_works_without_a_connection(monkeypatch, confirm):
    calls = league_process_calls(monkeypatch, ["LeagueClient.exe"])

    async def check(app, pilot):
        assert not app.connected
        await pilot.press("1", "4", "enter")
        await pilot.pause()
        assert app.screen.query_one("#confirm", Button).label.plain == "Kill League"

        await pilot.click("#confirm" if confirm else "#cancel")
        await wait_for_workers(app, pilot)

        assert len(app.screen_stack) == 1
        assert calls == (["kill"] if confirm else [])

    run_app_test(check)


def test_kill_league_offers_to_close_a_riot_client_running_alone(monkeypatch):
    calls = league_process_calls(monkeypatch, [], ["RiotClientServices.exe"])

    async def check(app, pilot):
        await pilot.press("1", "4", "enter")
        await pilot.pause()
        await pilot.click("#confirm")
        await wait_for_workers(app, pilot)

        assert calls == ["kill"]

    run_app_test(check)


def test_start_league_launches_at_once_when_league_is_closed(monkeypatch):
    # An open Riot Client alone is no reason to ask.
    calls = league_process_calls(monkeypatch, [], ["RiotClientServices.exe"])

    async def check(app, pilot):
        assert not app.connected
        await pilot.press("1", "5", "enter")
        await wait_for_workers(app, pilot)

        assert len(app.screen_stack) == 1
        assert calls == ["start"]

    run_app_test(check)


def test_start_league_asks_before_restarting_a_running_client(monkeypatch):
    calls = league_process_calls(monkeypatch, ["LeagueClient.exe"])

    async def check(app, pilot):
        await pilot.press("1", "5", "enter")
        await pilot.pause()
        assert app.screen.query_one("#confirm", Button).label.plain == "Restart League"
        assert calls == []

        await pilot.click("#confirm")
        await wait_for_workers(app, pilot)

        assert calls == ["start"]

    run_app_test(check)
