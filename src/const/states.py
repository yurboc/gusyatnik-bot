"""FSM-состояния бота."""

from aiogram.fsm.state import State, StatesGroup


class NewGame(StatesGroup):
    title = State()
    budget = State()
    event_at = State()
    reg_deadline = State()


class Wishes(StatesGroup):
    wishes = State()
    about = State()
