from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

from app.core.config import get_settings

TEMPLATES_BUTTON = "\U0001F3A8 \u0428\u0430\u0431\u043B\u043E\u043D\u044B"
STYLE_BUTTON = "\U0001F4AC \u0421\u0432\u043E\u0439 \u0441\u0442\u0438\u043B\u044C"
EDIT_BUTTON = "\U0001F5BC \u0420\u0435\u0434\u0430\u043A\u0442\u0438\u0440\u043E\u0432\u0430\u0442\u044C \u0444\u043E\u0442\u043E"
PROFILE_BUTTON = "\U0001F464 \u041F\u0440\u043E\u0444\u0438\u043B\u044C"
BUY_GENERATIONS_BUTTON = "\u041A\u0443\u043F\u0438\u0442\u044C \u0433\u0435\u043D\u0435\u0440\u0430\u0446\u0438\u0438"
BACK_BUTTON = "\u2B05\uFE0F \u041D\u0430\u0437\u0430\u0434"
HOME_BUTTON = "\U0001F3E0 \u0413\u043B\u0430\u0432\u043D\u043E\u0435 \u043C\u0435\u043D\u044E"
CANCEL_BUTTON = "\u274C \u041E\u0442\u043C\u0435\u043D\u0438\u0442\u044C"
RETRY_BUTTON = "\U0001F501 \u0421\u0433\u0435\u043D\u0435\u0440\u0438\u0440\u043E\u0432\u0430\u0442\u044C \u0435\u0449\u0451"
REFINE_BUTTON = "\u270F\uFE0F \u0412\u043D\u0435\u0441\u0442\u0438 \u043F\u0440\u0430\u0432\u043A\u0438"
PROMPT_EXAMPLES_BUTTON = "\U0001F4A1 \u041F\u0440\u0438\u043C\u0435\u0440\u044B \u043F\u0440\u043E\u043C\u0442\u043E\u0432"
EDIT_PROMPT_EXAMPLES_BUTTON = "\U0001F4A1 \u041F\u0440\u0438\u043C\u0435\u0440\u044B \u043F\u0440\u043E\u043C\u0442\u043E\u0432 \u0434\u043B\u044F \u043F\u0440\u0430\u0432\u043A\u0438"
CHOOSE_TEMPLATE_BUTTON = "\U0001F3A8 \u0412\u044B\u0431\u0440\u0430\u0442\u044C \u0448\u0430\u0431\u043B\u043E\u043D"
COPY_REF_LINK_BUTTON = "\U0001F517 \u0421\u043A\u043E\u043F\u0438\u0440\u043E\u0432\u0430\u0442\u044C \u0440\u0435\u0444\u0435\u0440\u0430\u043B\u044C\u043D\u0443\u044E \u0441\u0441\u044B\u043B\u043A\u0443"


def build_webapp_url() -> str | None:
    settings = get_settings()
    if not settings.validated_webapp_public_url:
        return None
    return settings.webapp_public_url.strip()


def get_templates_webapp_url() -> str | None:
    return build_webapp_url()


def get_main_menu_keyboard() -> ReplyKeyboardMarkup:
    templates_button = KeyboardButton(text=TEMPLATES_BUTTON)
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                templates_button,
                KeyboardButton(text=STYLE_BUTTON),
            ],
            [
                KeyboardButton(text=EDIT_BUTTON),
                KeyboardButton(text=PROFILE_BUTTON),
            ],
        ],
        resize_keyboard=True,
    )


def get_back_only_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BACK_BUTTON)]],
        resize_keyboard=True,
    )


def get_back_with_examples_keyboard(*, examples_button_text: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BACK_BUTTON), KeyboardButton(text=examples_button_text)]],
        resize_keyboard=True,
    )


def get_generation_followup_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=RETRY_BUTTON)],
            [KeyboardButton(text=REFINE_BUTTON)],
            [KeyboardButton(text=HOME_BUTTON)],
        ],
        resize_keyboard=True,
    )


def get_flow_navigation_keyboard(*, include_back: bool = True) -> ReplyKeyboardMarkup:
    if not include_back:
        return ReplyKeyboardMarkup(keyboard=[], resize_keyboard=True)
    return get_back_only_keyboard()


def get_paywall_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BUY_GENERATIONS_BUTTON)],
            [KeyboardButton(text=PROFILE_BUTTON), KeyboardButton(text=HOME_BUTTON)],
        ],
        resize_keyboard=True,
    )
