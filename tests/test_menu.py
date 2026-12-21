"""Меню команд: в группе доступны те же команды, что и раньше."""

from bot_main import (
    GROUP_MENU,
    ORGANIZER_COMMANDS,
    PARTICIPANT_COMMANDS,
    PRIVATE_MENU,
)

REMOVED = {"received", "reveal", "export"}


def test_group_menu_has_organizer_commands():
    group = {command.command for command in GROUP_MENU}
    organizer = {command.command for command in ORGANIZER_COMMANDS}
    assert organizer <= group
    assert "help" in group


def test_removed_commands_absent_from_menus():
    for menu in (GROUP_MENU, PRIVATE_MENU):
        names = {command.command for command in menu}
        assert not names & REMOVED, names & REMOVED


def test_group_menu_has_only_known_commands():
    known = {command.command for command in PARTICIPANT_COMMANDS + ORGANIZER_COMMANDS}
    for command in GROUP_MENU:
        assert command.command in known
        assert command.description
