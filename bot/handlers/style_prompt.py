from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

try:
    from aiogram.types import CopyTextButton
except ImportError:
    CopyTextButton = None  # type: ignore[assignment]

from app.bot.keyboards import (
    BACK_BUTTON,
    EDIT_PROMPT_EXAMPLES_BUTTON,
    PROMPT_EXAMPLES_BUTTON,
    get_back_only_keyboard,
    get_back_with_examples_keyboard,
    get_main_menu_keyboard,
    get_paywall_keyboard,
)
from app.bot.keyboards.main import EDIT_BUTTON, STYLE_BUTTON
from app.bot.states import StyleGenerationStates
from app.db.enums import GenerationMode
from app.db.models.generation import Generation
from app.db.session import AsyncSessionLocal
from app.services import balance_service, generation_service, user_service
from app.services.exceptions import GenerationAlreadyRunningError, InsufficientBalanceError
from app.services.prompt_payload import compose_prompt_text, parse_prompt_markers
from app.services.prompt_templates import (
    PROMPT_CATEGORY_CUSTOM_STYLE,
    PROMPT_CATEGORY_PHOTO_EDIT,
    PROMPT_CATEGORY_REFINE,
    build_custom_style_prompt,
    build_photo_edit_prompt,
    build_refine_prompt,
    get_prompt_template,
    list_prompt_examples,
)

router = Router(name="style_prompt_handler")
logger = logging.getLogger(__name__)

STYLE_BUTTONS = {
    STYLE_BUTTON,
    "Свой стиль",
    "💬 Свой стиль",
    "🗨 Свой стиль",
}
EDIT_BUTTONS = {EDIT_BUTTON, "🛠 Редактировать фото", "🖼 Редактировать фото"}

MODE_PROMPT_ONLY = "prompt_only"
MODE_EDIT_IMAGE = "edit_image"
MODE_REFINE = "refine"

FLOW_ORIGIN_PROMPT_ONLY = "prompt_only"
FLOW_ORIGIN_EDIT_IMAGE = "edit_image"
FLOW_ORIGIN_TEMPLATE = "template"
FLOW_ORIGIN_VALUES = {
    FLOW_ORIGIN_PROMPT_ONLY,
    FLOW_ORIGIN_EDIT_IMAGE,
    FLOW_ORIGIN_TEMPLATE,
}

STATE_MODE_KEY = "generation_mode"
STATE_EDIT_PHOTO_KEY = "edit_photo_file_id"
STATE_REFINE_SOURCE_GENERATION_ID_KEY = "refine_source_generation_id"
STATE_REFINE_ORIGIN_FLOW_KEY = "refine_origin_flow"
STATE_CUSTOM_STYLE_TEMPLATE_ID_KEY = "custom_style_template_id"
STATE_PHOTO_EDIT_TEMPLATE_ID_KEY = "photo_edit_template_id"
STATE_REFINE_TEMPLATE_ID_KEY = "refine_template_id"
PROMPT_EXAMPLE_CALLBACK_PREFIX = "prompt_example"


async def _reset_flow_state(*, state: FSMContext, generation_mode: str) -> None:
    await state.clear()
    await state.update_data(
        **{
            STATE_MODE_KEY: generation_mode,
            STATE_EDIT_PHOTO_KEY: None,
            STATE_REFINE_SOURCE_GENERATION_ID_KEY: None,
            STATE_REFINE_ORIGIN_FLOW_KEY: None,
            STATE_CUSTOM_STYLE_TEMPLATE_ID_KEY: None,
            STATE_PHOTO_EDIT_TEMPLATE_ID_KEY: None,
            STATE_REFINE_TEMPLATE_ID_KEY: None,
        }
    )


def resolve_flow_origin_from_generation(generation: Generation) -> str:
    parsed = parse_prompt_markers(generation.prompt_text)
    explicit_origin = str(parsed.markers.get("flow_origin") or "").strip().lower()
    if explicit_origin in FLOW_ORIGIN_VALUES:
        return explicit_origin

    if generation.mode == GenerationMode.TEMPLATE:
        return FLOW_ORIGIN_TEMPLATE
    if parsed.markers.get("webapp_template_slug"):
        return FLOW_ORIGIN_TEMPLATE
    if generation.mode == GenerationMode.EDIT:
        return FLOW_ORIGIN_EDIT_IMAGE
    return FLOW_ORIGIN_PROMPT_ONLY


async def begin_refine_flow(
    *,
    message: Message,
    state: FSMContext,
    source_generation: Generation,
    prompt_text: str,
) -> None:
    source_flow_origin = resolve_flow_origin_from_generation(source_generation)
    await _reset_flow_state(state=state, generation_mode=MODE_REFINE)
    await state.update_data(
        **{
            STATE_REFINE_SOURCE_GENERATION_ID_KEY: source_generation.id,
            STATE_REFINE_ORIGIN_FLOW_KEY: source_flow_origin,
        }
    )
    await state.set_state(StyleGenerationStates.waiting_for_refine_instruction)
    await message.answer(
        prompt_text,
        reply_markup=get_back_with_examples_keyboard(
            examples_button_text=EDIT_PROMPT_EXAMPLES_BUTTON,
        ),
    )


def _format_examples_message(*, category: str) -> str:
    examples = list_prompt_examples(category)
    lines: list[str] = []
    for index, item in enumerate(examples, start=1):
        lines.append(f"{index}. {item.title}")
        lines.append(item.user_facing_text)
        lines.append("")
    return "\n".join(lines).strip()


def _get_prompt_example_by_id(*, category: str, template_id: str):
    for item in list_prompt_examples(category):
        if item.id == template_id:
            return item
    return None


def _copyable_example_text(text: str) -> str:
    return (
        text.replace("{user_prompt}", "[описание]")
        .replace("{user_instruction}", "[правка]")
        .replace("{user_edit}", "[правка]")
        .strip()
    )


def _telegram_copy_text(text: str) -> str:
    """Keep copy_text compatible with Telegram's 256 character button limit."""
    result = " ".join((text or "").split())
    replacements = (
        ("высокая детализация", "детализация"),
        ("высокую детализацию", "детализацию"),
        ("профессиональная фотография", "проф. фотография"),
        ("профессиональную дорогую фотографию", "дорогую проф. фотографию"),
        ("детализированная сцена", "детальная сцена"),
        ("кинематографичная композиция", "кино-композиция"),
        ("высокое качество, ", ""),
        ("высокая чёткость", "чёткость"),
    )
    for old, new in replacements:
        if len(result) <= 256:
            break
        result = result.replace(old, new)
    if len(result) > 256:
        result = result[:253].rstrip(" ,.;") + "..."
    return result


def _build_prompt_examples_keyboard(*, category: str, examples: list) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    current_row: list[InlineKeyboardButton] = []
    for index, item in enumerate(examples, start=1):
        copy_text = _telegram_copy_text(_copyable_example_text(item.user_facing_text))
        button_kwargs: dict[str, object] = {"text": f"Скопировать {index}"}
        if CopyTextButton is not None and copy_text:
            try:
                button_kwargs["copy_text"] = CopyTextButton(text=copy_text)
            except TypeError:
                button_kwargs = {
                    "text": f"Показать {index}",
                    "callback_data": f"{PROMPT_EXAMPLE_CALLBACK_PREFIX}:{category}:{item.id}",
                }
        else:
            button_kwargs = {
                "text": f"Показать {index}",
                "callback_data": f"{PROMPT_EXAMPLE_CALLBACK_PREFIX}:{category}:{item.id}",
            }
        current_row.append(InlineKeyboardButton(**button_kwargs))
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _send_prompt_examples(*, message: Message, category: str) -> None:
    examples = list_prompt_examples(category)
    if not examples:
        await message.answer("Для этого режима примеры временно недоступны.", reply_markup=get_back_only_keyboard())
        return

    lines = ["Нажми кнопку нужного примера, замени детали под себя и отправь текст мне.", ""]
    for index, item in enumerate(examples, start=1):
        lines.append(f"{index}. {item.title}")
        lines.append(_copyable_example_text(item.user_facing_text))
        lines.append("")
    await message.answer(
        "\n".join(lines).strip(),
        reply_markup=_build_prompt_examples_keyboard(category=category, examples=examples),
    )


def _compose_provider_prompt_payload(
    *,
    clean_provider_prompt: str,
    prompt_category: str,
    template_id: str,
    provider_prompt_type: str,
    flow_origin: str,
    source_generation_id: int | None = None,
) -> str:
    return compose_prompt_text(
        clean_prompt_text=clean_provider_prompt,
        markers={
            "prompt_template_category": prompt_category,
            "prompt_template_id": template_id,
            "provider_prompt_type": provider_prompt_type,
            "flow_origin": flow_origin,
            "source_generation_id": source_generation_id,
        },
    )


@router.message(F.text.in_(STYLE_BUTTONS))
async def start_prompt_only_flow(message: Message, state: FSMContext) -> None:
    telegram_id = message.from_user.id if message.from_user else None
    logger.info(
        "User flow selected: telegram_id=%s flow=custom_style generation_mode=%s",
        telegram_id,
        MODE_PROMPT_ONLY,
    )
    await _reset_flow_state(state=state, generation_mode=MODE_PROMPT_ONLY)
    await state.set_state(StyleGenerationStates.waiting_for_prompt_only_text)
    await message.answer(
        "Опиши изображение, которое хочешь создать.\n"
        "Для лучшего результата нажми «💡 Примеры промтов».",
        reply_markup=get_back_with_examples_keyboard(
            examples_button_text=PROMPT_EXAMPLES_BUTTON,
        ),
    )


@router.message(F.text.in_(EDIT_BUTTONS))
async def start_edit_flow(message: Message, state: FSMContext) -> None:
    telegram_id = message.from_user.id if message.from_user else None
    logger.info(
        "User flow selected: telegram_id=%s flow=photo_edit generation_mode=%s",
        telegram_id,
        MODE_EDIT_IMAGE,
    )
    await _reset_flow_state(state=state, generation_mode=MODE_EDIT_IMAGE)
    await state.set_state(StyleGenerationStates.waiting_for_edit_photo)
    await message.answer(
        "Отправь одно фото для редактирования.\n"
        "После фото я спрошу, что изменить.",
        reply_markup=get_back_only_keyboard(),
    )


@router.message(StyleGenerationStates.waiting_for_prompt_only_text, F.text == PROMPT_EXAMPLES_BUTTON)
async def show_custom_style_examples(message: Message) -> None:
    logger.info(
        "Prompt examples requested: telegram_id=%s category=%s",
        message.from_user.id if message.from_user else None,
        PROMPT_CATEGORY_CUSTOM_STYLE,
    )
    await _send_prompt_examples(message=message, category=PROMPT_CATEGORY_CUSTOM_STYLE)

@router.message(
    StyleGenerationStates.waiting_for_edit_instruction,
    F.text == EDIT_PROMPT_EXAMPLES_BUTTON,
)
@router.message(
    StyleGenerationStates.waiting_for_refine_instruction,
    F.text == EDIT_PROMPT_EXAMPLES_BUTTON,
)
async def show_edit_examples(message: Message, state: FSMContext) -> None:
    current_state = await state.get_state()
    category = (
        PROMPT_CATEGORY_REFINE
        if current_state == StyleGenerationStates.waiting_for_refine_instruction.state
        else PROMPT_CATEGORY_PHOTO_EDIT
    )
    logger.info(
        "Prompt examples requested: telegram_id=%s category=%s state=%s",
        message.from_user.id if message.from_user else None,
        category,
        current_state,
    )
    await _send_prompt_examples(message=message, category=category)


@router.callback_query(F.data.startswith(f"{PROMPT_EXAMPLE_CALLBACK_PREFIX}:"))
async def prompt_example_callback(callback: CallbackQuery) -> None:
    raw_data = str(callback.data or "")
    _prefix, _sep, payload = raw_data.partition(":")
    category, _sep, template_id = payload.partition(":")
    example = _get_prompt_example_by_id(category=category, template_id=template_id)
    if example is None:
        await callback.answer("Пример не найден.", show_alert=False)
        return

    await callback.answer("Пример отправлен ниже.", show_alert=False)
    if callback.message is not None:
        await callback.message.answer(_copyable_example_text(example.user_facing_text), reply_markup=get_back_only_keyboard())

@router.message(StyleGenerationStates.waiting_for_prompt_only_text, F.text == BACK_BUTTON)
async def back_from_prompt_only(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Возвращаю в главное меню.", reply_markup=get_main_menu_keyboard())


@router.message(StyleGenerationStates.waiting_for_edit_photo, F.text == BACK_BUTTON)
async def back_from_edit_photo(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Возвращаю в главное меню.", reply_markup=get_main_menu_keyboard())


@router.message(StyleGenerationStates.waiting_for_edit_instruction, F.text == BACK_BUTTON)
async def back_from_edit_instruction(message: Message, state: FSMContext) -> None:
    await state.update_data(**{STATE_EDIT_PHOTO_KEY: None})
    await state.set_state(StyleGenerationStates.waiting_for_edit_photo)
    await message.answer(
        "Шаг назад. Отправь новое фото для редактирования.",
        reply_markup=get_back_only_keyboard(),
    )


@router.message(StyleGenerationStates.waiting_for_refine_instruction, F.text == BACK_BUTTON)
async def back_from_refine_instruction(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Возвращаю в главное меню.", reply_markup=get_main_menu_keyboard())


@router.message(StyleGenerationStates.waiting_for_prompt_only_text, F.text)
async def handle_prompt_only_text(message: Message, state: FSMContext) -> None:
    user_prompt = (message.text or "").strip()
    if not user_prompt:
        await message.answer(
            "Опиши текстом, какое изображение создать.",
            reply_markup=get_back_with_examples_keyboard(
                examples_button_text=PROMPT_EXAMPLES_BUTTON,
            ),
        )
        return

    state_data = await state.get_data()
    selected_template_id = state_data.get(STATE_CUSTOM_STYLE_TEMPLATE_ID_KEY)
    selected_template = get_prompt_template(
        PROMPT_CATEGORY_CUSTOM_STYLE,
        template_id=selected_template_id,
    )
    provider_prompt = build_custom_style_prompt(
        user_prompt=user_prompt,
        template_id=selected_template.id,
    )
    prompt_payload = _compose_provider_prompt_payload(
        clean_provider_prompt=provider_prompt,
        prompt_category=PROMPT_CATEGORY_CUSTOM_STYLE,
        template_id=selected_template.id,
        provider_prompt_type="custom_style",
        flow_origin=FLOW_ORIGIN_PROMPT_ONLY,
    )
    logger.info(
        "Prompt build selected: telegram_id=%s category=%s template_id=%s provider_prompt_type=%s flow=%s",
        message.from_user.id if message.from_user else None,
        PROMPT_CATEGORY_CUSTOM_STYLE,
        selected_template.id,
        "custom_style",
        MODE_PROMPT_ONLY,
    )
    await _launch_generation(
        message=message,
        state=state,
        mode=GenerationMode.PROMPT,
        flow_mode=MODE_PROMPT_ONLY,
        generation_prompt=prompt_payload,
        input_photo_reference=None,
        prompt_category=PROMPT_CATEGORY_CUSTOM_STYLE,
        template_id=selected_template.id,
        provider_prompt_type="custom_style",
        refinement_target_generation_id=None,
    )


@router.message(StyleGenerationStates.waiting_for_prompt_only_text, F.photo)
async def handle_prompt_only_photo(message: Message) -> None:
    await message.answer(
        "В этом режиме фото не нужно. Просто отправь текстовый запрос.",
        reply_markup=get_back_with_examples_keyboard(
            examples_button_text=PROMPT_EXAMPLES_BUTTON,
        ),
    )


@router.message(StyleGenerationStates.waiting_for_prompt_only_text)
async def handle_prompt_only_invalid(message: Message) -> None:
    await message.answer(
        "Опиши текстом, какое изображение создать.",
        reply_markup=get_back_with_examples_keyboard(
            examples_button_text=PROMPT_EXAMPLES_BUTTON,
        ),
    )


@router.message(StyleGenerationStates.waiting_for_edit_photo, F.photo)
async def handle_edit_photo(message: Message, state: FSMContext) -> None:
    photo = message.photo[-1]
    await state.update_data(
        **{
            STATE_MODE_KEY: MODE_EDIT_IMAGE,
            STATE_EDIT_PHOTO_KEY: photo.file_id,
        }
    )
    logger.info(
        "Edit source photo received: telegram_id=%s generation_mode=%s has_input_image=%s",
        message.from_user.id if message.from_user else None,
        MODE_EDIT_IMAGE,
        True,
    )
    await state.set_state(StyleGenerationStates.waiting_for_edit_instruction)
    await message.answer(
        "Теперь напиши, что изменить. Чем точнее правка, тем лучше результат.",
        reply_markup=get_back_with_examples_keyboard(
            examples_button_text=EDIT_PROMPT_EXAMPLES_BUTTON,
        ),
    )


@router.message(StyleGenerationStates.waiting_for_edit_photo)
async def handle_edit_photo_invalid(message: Message) -> None:
    await message.answer(
        "Отправь одно фото для редактирования.",
        reply_markup=get_back_only_keyboard(),
    )


@router.message(StyleGenerationStates.waiting_for_edit_instruction, F.text)
async def handle_edit_instruction(message: Message, state: FSMContext) -> None:
    user_instruction = (message.text or "").strip()
    if not user_instruction:
        await message.answer(
            "Теперь напиши, что изменить. Чем точнее правка, тем лучше результат.",
            reply_markup=get_back_with_examples_keyboard(
                examples_button_text=EDIT_PROMPT_EXAMPLES_BUTTON,
            ),
        )
        return

    data = await state.get_data()
    edit_photo_file_id = data.get(STATE_EDIT_PHOTO_KEY)
    if not edit_photo_file_id:
        logger.warning(
            "Edit flow missing photo reference: telegram_id=%s",
            message.from_user.id if message.from_user else None,
        )
        await _reset_flow_state(state=state, generation_mode=MODE_EDIT_IMAGE)
        await state.set_state(StyleGenerationStates.waiting_for_edit_photo)
        await message.answer(
            "Фото не найдено. Отправь одно фото для редактирования.",
            reply_markup=get_back_only_keyboard(),
        )
        return

    selected_template_id = data.get(STATE_PHOTO_EDIT_TEMPLATE_ID_KEY)
    selected_template = get_prompt_template(
        PROMPT_CATEGORY_PHOTO_EDIT,
        template_id=selected_template_id,
    )
    provider_prompt = build_photo_edit_prompt(
        user_instruction=user_instruction,
        template_id=selected_template.id,
    )
    prompt_payload = _compose_provider_prompt_payload(
        clean_provider_prompt=provider_prompt,
        prompt_category=PROMPT_CATEGORY_PHOTO_EDIT,
        template_id=selected_template.id,
        provider_prompt_type="photo_edit",
        flow_origin=FLOW_ORIGIN_EDIT_IMAGE,
    )
    logger.info(
        "Prompt build selected: telegram_id=%s category=%s template_id=%s provider_prompt_type=%s flow=%s",
        message.from_user.id if message.from_user else None,
        PROMPT_CATEGORY_PHOTO_EDIT,
        selected_template.id,
        "photo_edit",
        MODE_EDIT_IMAGE,
    )
    await _launch_generation(
        message=message,
        state=state,
        mode=GenerationMode.EDIT,
        flow_mode=MODE_EDIT_IMAGE,
        generation_prompt=prompt_payload,
        input_photo_reference=edit_photo_file_id,
        prompt_category=PROMPT_CATEGORY_PHOTO_EDIT,
        template_id=selected_template.id,
        provider_prompt_type="photo_edit",
        refinement_target_generation_id=None,
    )


@router.message(StyleGenerationStates.waiting_for_edit_instruction)
async def handle_edit_instruction_invalid(message: Message) -> None:
    await message.answer(
        "Теперь напиши, что изменить. Чем точнее правка, тем лучше результат.",
        reply_markup=get_back_with_examples_keyboard(
            examples_button_text=EDIT_PROMPT_EXAMPLES_BUTTON,
        ),
    )


@router.message(StyleGenerationStates.waiting_for_refine_instruction, F.text)
async def handle_refine_instruction(message: Message, state: FSMContext) -> None:
    user_edit = (message.text or "").strip()
    if not user_edit:
        await message.answer(
            "Напиши точнее, что изменить в изображении.",
            reply_markup=get_back_with_examples_keyboard(
                examples_button_text=EDIT_PROMPT_EXAMPLES_BUTTON,
            ),
        )
        return

    data = await state.get_data()
    refine_source_generation_id = data.get(STATE_REFINE_SOURCE_GENERATION_ID_KEY)
    refine_origin_flow = str(data.get(STATE_REFINE_ORIGIN_FLOW_KEY) or "").strip()
    if refine_origin_flow not in FLOW_ORIGIN_VALUES:
        refine_origin_flow = FLOW_ORIGIN_EDIT_IMAGE

    if not isinstance(refine_source_generation_id, int):
        logger.warning(
            "Refine flow missing source generation id: telegram_id=%s",
            message.from_user.id if message.from_user else None,
        )
        await state.clear()
        await message.answer(
            "Не удалось определить изображение для правки. Нажми «✏️ Внести правки» ещё раз.",
            reply_markup=get_main_menu_keyboard(),
        )
        return

    selected_template_id = data.get(STATE_REFINE_TEMPLATE_ID_KEY)
    selected_template = get_prompt_template(
        PROMPT_CATEGORY_REFINE,
        template_id=selected_template_id,
    )
    provider_prompt = build_refine_prompt(
        user_edit=user_edit,
        template_id=selected_template.id,
    )
    prompt_payload = _compose_provider_prompt_payload(
        clean_provider_prompt=provider_prompt,
        prompt_category=PROMPT_CATEGORY_REFINE,
        template_id=selected_template.id,
        provider_prompt_type="refine",
        flow_origin=refine_origin_flow,
        source_generation_id=refine_source_generation_id,
    )
    logger.info(
        "Prompt build selected: telegram_id=%s category=%s template_id=%s provider_prompt_type=%s flow=%s refinement_target_generation_id=%s",
        message.from_user.id if message.from_user else None,
        PROMPT_CATEGORY_REFINE,
        selected_template.id,
        "refine",
        MODE_REFINE,
        refine_source_generation_id,
    )
    await _launch_generation(
        message=message,
        state=state,
        mode=GenerationMode.EDIT,
        flow_mode=MODE_REFINE,
        generation_prompt=prompt_payload,
        input_photo_reference=f"generation:{refine_source_generation_id}",
        prompt_category=PROMPT_CATEGORY_REFINE,
        template_id=selected_template.id,
        provider_prompt_type="refine",
        refinement_target_generation_id=refine_source_generation_id,
    )


@router.message(StyleGenerationStates.waiting_for_refine_instruction)
async def handle_refine_instruction_invalid(message: Message) -> None:
    await message.answer(
        "Напиши точнее, что изменить в изображении.",
        reply_markup=get_back_with_examples_keyboard(
            examples_button_text=EDIT_PROMPT_EXAMPLES_BUTTON,
        ),
    )


async def _launch_generation(
    *,
    message: Message,
    state: FSMContext,
    mode: GenerationMode,
    flow_mode: str,
    generation_prompt: str,
    input_photo_reference: str | None,
    prompt_category: str,
    template_id: str,
    provider_prompt_type: str,
    refinement_target_generation_id: int | None,
) -> None:
    telegram_user = message.from_user
    if telegram_user is None:
        await state.clear()
        await message.answer("Не удалось определить пользователя. Отправь /start.")
        return

    user_id: int | None = None
    generation_id: int | None = None
    try:
        async with AsyncSessionLocal() as session:
            user = await user_service.get_by_telegram_id(session=session, telegram_id=telegram_user.id)
            if user is None:
                await state.clear()
                await message.answer("Профиль не найден. Отправь /start.", reply_markup=get_main_menu_keyboard())
                return
            if user.is_blocked:
                await state.clear()
                await message.answer(
                    "Профиль временно ограничен. Напиши в поддержку для разблокировки.",
                    reply_markup=get_main_menu_keyboard(),
                )
                return
            user_id = user.id

        logger.info(
            "Generation launch requested: telegram_id=%s user_id=%s flow_mode=%s db_mode=%s prompt_len=%s has_input_image=%s prompt_category=%s template_id=%s provider_prompt_type=%s refinement_target_generation_id=%s",
            telegram_user.id,
            user_id,
            flow_mode,
            mode.value,
            len(generation_prompt),
            bool(input_photo_reference),
            prompt_category,
            template_id,
            provider_prompt_type,
            refinement_target_generation_id,
        )
        generation = await generation_service.create_generation(
            user_id=user_id,
            mode=mode,
            prompt_text=generation_prompt,
            input_photo_reference=input_photo_reference,
            input_count=1,
        )
        generation_id = generation.id
        async with AsyncSessionLocal() as session:
            balance = await balance_service.get_balance(session=session, user_id=user_id)

        logger.info(
            "Generation launch completed: telegram_id=%s user_id=%s generation_id=%s flow_mode=%s db_mode=%s has_input_image=%s balance=%s prompt_category=%s template_id=%s provider_prompt_type=%s refinement_target_generation_id=%s",
            telegram_user.id,
            user_id,
            generation_id,
            flow_mode,
            mode.value,
            bool(input_photo_reference),
            balance,
            prompt_category,
            template_id,
            provider_prompt_type,
            refinement_target_generation_id,
        )
    except InsufficientBalanceError:
        logger.info(
            "Insufficient balance for generation launch: telegram_id=%s flow_mode=%s db_mode=%s prompt_category=%s template_id=%s provider_prompt_type=%s",
            telegram_user.id,
            flow_mode,
            mode.value,
            prompt_category,
            template_id,
            provider_prompt_type,
        )
        await state.clear()
        await message.answer(
            "У тебя закончились генерации. Выбери пакет и продолжи.",
            reply_markup=get_paywall_keyboard(),
        )
        return
    except GenerationAlreadyRunningError:
        logger.info(
            "Generation launch blocked by active generation: telegram_id=%s user_id=%s flow_mode=%s db_mode=%s prompt_category=%s template_id=%s provider_prompt_type=%s",
            telegram_user.id,
            user_id,
            flow_mode,
            mode.value,
            prompt_category,
            template_id,
            provider_prompt_type,
        )
        await message.answer("⏳ Подожди, предыдущая генерация ещё выполняется.")
        return
    except Exception:
        logger.exception(
            "Generation launch failed: telegram_id=%s user_id=%s flow_mode=%s db_mode=%s has_input_image=%s generation_id=%s prompt_category=%s template_id=%s provider_prompt_type=%s refinement_target_generation_id=%s",
            telegram_user.id,
            user_id,
            flow_mode,
            mode.value,
            bool(input_photo_reference),
            generation_id,
            prompt_category,
            template_id,
            provider_prompt_type,
            refinement_target_generation_id,
        )
        await state.clear()
        await message.answer(
            "Не удалось запустить генерацию. Попробуй ещё раз через минуту.",
            reply_markup=get_main_menu_keyboard(),
        )
        return

    await state.clear()
    await message.answer(
        f"🎨 Генерация запущена...\nТекущий баланс: {balance} генераций.",
        reply_markup=get_main_menu_keyboard(),
    )


