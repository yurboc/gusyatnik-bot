"""Меню команд: в общем чате не должно быть организаторских команд."""

from bot_main import GROUP_MENU, ORGANIZER_COMMANDS, PARTICIPANT_COMMANDS


def test_group_menu_has_no_organizer_commands():
    group = {command.command for command in GROUP_MENU}
    organizer = {command.command for command in ORGANIZER_COMMANDS}
    assert not group & organizer, group & organizer


def test_group_menu_has_only_known_commands():
    known = {command.command for command in PARTICIPANT_COMMANDS + ORGANIZER_COMMANDS}
    for command in GROUP_MENU:
        assert command.command in known
        assert command.description
