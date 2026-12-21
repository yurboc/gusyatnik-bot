"""Inline-клавиатуры."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from const import text as T


def invite_keyboard(link: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=T.INVITE_BUTTON, url=link)]]
    )


def confirm_keyboard(action: str, game_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=T.CONFIRM_YES, callback_data=f"confirm:{action}:{game_id}"
                ),
                InlineKeyboardButton(
                    text=T.CONFIRM_NO, callback_data=f"cancel:{action}:{game_id}"
                ),
            ]
        ]
    )
