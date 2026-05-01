from __future__ import annotations

from dataclasses import dataclass

PROMPT_CATEGORY_CUSTOM_STYLE = "custom_style"
PROMPT_CATEGORY_PHOTO_EDIT = "photo_edit"
PROMPT_CATEGORY_REFINE = "refine"


@dataclass(frozen=True, slots=True)
class PromptTemplateEntry:
    id: str
    title: str
    user_facing_text: str
    provider_template: str
    category: str


_CUSTOM_STYLE_PROMPTS: tuple[PromptTemplateEntry, ...] = (
    PromptTemplateEntry(
        id="custom_style_01",
        title="Кинематографичный портрет",
        user_facing_text=(
            "Фотореалистичное изображение: {user_prompt}. Естественное освещение, мягкие тени, "
            "детализированная сцена, высокая детализация, профессиональная фотография, объектив 35мм, "
            "глубина резкости, реалистичные текстуры, кинематографичная композиция, высокое качество, 4k."
        ),
        provider_template=(
            "Фотореалистичное изображение: {user_prompt}. Естественное освещение, мягкие тени, "
            "детализированная сцена, высокая детализация, профессиональная фотография, объектив 35мм, "
            "глубина резкости, реалистичные текстуры, кинематографичная композиция, высокое качество, 4k."
        ),
        category=PROMPT_CATEGORY_CUSTOM_STYLE,
    ),
    PromptTemplateEntry(
        id="custom_style_02",
        title="Премиум editorial",
        user_facing_text=(
            "Премиальное фотореалистичное изображение: {user_prompt}. Дорогая эстетика, аккуратная композиция, "
            "мягкий естественный свет, ощущение люкса, высокая детализация, профессиональная съёмка, чёткий фокус, "
            "чистые материалы, высокая чёткость, 4k."
        ),
        provider_template=(
            "Премиальное фотореалистичное изображение: {user_prompt}. Дорогая эстетика, аккуратная композиция, "
            "мягкий естественный свет, ощущение люкса, высокая детализация, профессиональная съёмка, чёткий фокус, "
            "чистые материалы, высокая чёткость, 4k."
        ),
        category=PROMPT_CATEGORY_CUSTOM_STYLE,
    ),
    PromptTemplateEntry(
        id="custom_style_03",
        title="Студийный lookbook",
        user_facing_text=(
            "Современное лайфстайл изображение: {user_prompt}. Естественная среда, мягкий дневной свет, "
            "чистая композиция, натуральные цвета, минималистичный стиль, высокая детализация, лёгкое размытие фона, "
            "эстетика соцсетей, фотореализм."
        ),
        provider_template=(
            "Современное лайфстайл изображение: {user_prompt}. Естественная среда, мягкий дневной свет, "
            "чистая композиция, натуральные цвета, минималистичный стиль, высокая детализация, лёгкое размытие фона, "
            "эстетика соцсетей, фотореализм."
        ),
        category=PROMPT_CATEGORY_CUSTOM_STYLE,
    ),
    PromptTemplateEntry(
        id="custom_style_04",
        title="Атмосферный lifestyle",
        user_facing_text=(
            "Сделай изображение как профессиональную дорогую фотографию: {user_prompt}. "
            "Улучшить композицию, сделать свет мягким и реалистичным, повысить детализацию, "
            "очистить цвета, максимальный фотореализм."
        ),
        provider_template=(
            "Сделай изображение как профессиональную дорогую фотографию: {user_prompt}. "
            "Улучшить композицию, сделать свет мягким и реалистичным, повысить детализацию, "
            "очистить цвета, максимальный фотореализм."
        ),
        category=PROMPT_CATEGORY_CUSTOM_STYLE,
    ),
)

_PHOTO_EDIT_PROMPTS: tuple[PromptTemplateEntry, ...] = (
    PromptTemplateEntry(
        id="photo_edit_01",
        title="Точечная правка объекта",
        user_facing_text=(
            "Улучши изображение: исправь освещение, сделай цвета более естественными, повысь резкость и детализацию, "
            "сохрани исходную композицию и объекты без изменений. Сделай изображение максимально реалистичным, "
            "как профессиональная фотография."
        ),
        provider_template=(
            "Улучши изображение: исправь освещение, сделай цвета более естественными, повысь резкость и детализацию, "
            "сохрани исходную композицию и объекты без изменений. Сделай изображение максимально реалистичным, "
            "как профессиональная фотография.\n"
            "Дополнительная правка пользователя: {user_instruction}."
        ),
        category=PROMPT_CATEGORY_PHOTO_EDIT,
    ),
    PromptTemplateEntry(
        id="photo_edit_02",
        title="Смена фона/света",
        user_facing_text=(
            "Улучшить изображение: добавь глубину сцены, мягкий свет, улучшить тени и освещение, "
            "сделать текстуры более детализированными. Сохрани все объекты и композицию без изменений, "
            "сделать результат более профессиональным."
        ),
        provider_template=(
            "Улучшить изображение: добавь глубину сцены, мягкий свет, улучшить тени и освещение, "
            "сделать текстуры более детализированными. Сохрани все объекты и композицию без изменений, "
            "сделать результат более профессиональным.\n"
            "Дополнительная правка пользователя: {user_instruction}."
        ),
        category=PROMPT_CATEGORY_PHOTO_EDIT,
    ),
    PromptTemplateEntry(
        id="photo_edit_03",
        title="Аккуратный ретуш",
        user_facing_text=(
            "Исправь освещение и цвет: сбалансируй тени и свет, сделай цвета естественными, "
            "повысь чёткость и детализацию. Не изменяй композицию, объекты и структуру изображения."
        ),
        provider_template=(
            "Исправь освещение и цвет: сбалансируй тени и свет, сделай цвета естественными, "
            "повысь чёткость и детализацию. Не изменяй композицию, объекты и структуру изображения.\n"
            "Дополнительная правка пользователя: {user_instruction}."
        ),
        category=PROMPT_CATEGORY_PHOTO_EDIT,
    ),
    PromptTemplateEntry(
        id="photo_edit_04",
        title="Добавить/убрать элементы",
        user_facing_text=(
            "Сделай изображение как профессиональную дорогую фотографию: улучшить композицию, "
            "сделать свет мягким и реалистичным, повысить детализацию, очистить цвета. "
            "Сохрани все объекты и расположение без изменений."
        ),
        provider_template=(
            "Сделай изображение как профессиональную дорогую фотографию: улучшить композицию, "
            "сделать свет мягким и реалистичным, повысить детализацию, очистить цвета. "
            "Сохрани все объекты и расположение без изменений.\n"
            "Дополнительная правка пользователя: {user_instruction}."
        ),
        category=PROMPT_CATEGORY_PHOTO_EDIT,
    ),
)

_REFINE_PROMPTS: tuple[PromptTemplateEntry, ...] = (
    PromptTemplateEntry(
        id="refine_01",
        title="Мягкая доработка",
        user_facing_text=(
            "Внеси изменение: {user_edit}. Сохрани исходную композицию, лица, пропорции, "
            "освещение и все детали. Измени только то, что указано. Ничего лишнего не менять. "
            "Сохрани фотореализм и высокое качество."
        ),
        provider_template=(
            "Внеси изменение: {user_edit}. Сохрани исходную композицию, лица, пропорции, "
            "освещение и все детали. Измени только то, что указано. Ничего лишнего не менять. "
            "Сохрани фотореализм и высокое качество."
        ),
        category=PROMPT_CATEGORY_REFINE,
    ),
    PromptTemplateEntry(
        id="refine_02",
        title="Усилить атмосферу",
        user_facing_text=(
            "Примени только это изменение: {user_edit}. Не меняй композицию, перспективу, "
            "освещение и объекты. Измени только указанную часть. Остальное оставить без изменений. "
            "Реалистичный результат."
        ),
        provider_template=(
            "Примени только это изменение: {user_edit}. Не меняй композицию, перспективу, "
            "освещение и объекты. Измени только указанную часть. Остальное оставить без изменений. "
            "Реалистичный результат."
        ),
        category=PROMPT_CATEGORY_REFINE,
    ),
    PromptTemplateEntry(
        id="refine_03",
        title="Детализация объекта",
        user_facing_text=(
            "Аккуратно измени изображение: {user_edit}. Сохрани структуру, цвета, освещение "
            "и все элементы сцены. Не перерисовывай изображение полностью. Сделай только лёгкое "
            "точечное изменение."
        ),
        provider_template=(
            "Аккуратно измени изображение: {user_edit}. Сохрани структуру, цвета, освещение "
            "и все элементы сцены. Не перерисовывай изображение полностью. Сделай только лёгкое "
            "точечное изменение."
        ),
        category=PROMPT_CATEGORY_REFINE,
    ),
    PromptTemplateEntry(
        id="refine_04",
        title="Финальный polish",
        user_facing_text=(
            "Осторожно измени изображение согласно: {user_edit}. Сохрани композицию, "
            "расположение объектов, освещение, перспективу и детали. Не создавай новое изображение. "
            "Измени только указанную часть. Максимальный реализм и точность."
        ),
        provider_template=(
            "Осторожно измени изображение согласно: {user_edit}. Сохрани композицию, "
            "расположение объектов, освещение, перспективу и детали. Не создавай новое изображение. "
            "Измени только указанную часть. Максимальный реализм и точность."
        ),
        category=PROMPT_CATEGORY_REFINE,
    ),
)

CUSTOM_STYLE_PROMPTS = _CUSTOM_STYLE_PROMPTS
PHOTO_EDIT_PROMPTS = _PHOTO_EDIT_PROMPTS
REFINE_PROMPTS = _REFINE_PROMPTS

_PROMPTS_BY_CATEGORY: dict[str, tuple[PromptTemplateEntry, ...]] = {
    PROMPT_CATEGORY_CUSTOM_STYLE: CUSTOM_STYLE_PROMPTS,
    PROMPT_CATEGORY_PHOTO_EDIT: PHOTO_EDIT_PROMPTS,
    PROMPT_CATEGORY_REFINE: REFINE_PROMPTS,
}

_STRICT_PRESERVATION_BLOCK = (
    "Strict preservation rules:\n"
    "- Preserve identity and face by default.\n"
    "- Preserve composition, layout, perspective, lighting, and background unless explicitly changed.\n"
    "- Preserve unrelated objects, text, and details.\n"
    "- Apply only requested edits; do not regenerate from scratch."
)

_STRICT_REFINE_PRESERVATION_BLOCK = (
    "Refine-specific preservation rules:\n"
    "- Keep the same person, face geometry, and expression unless user explicitly asks to change them.\n"
    "- Keep framing, camera angle, and scene structure.\n"
    "- Keep original visual hierarchy and unchanged regions pixel-consistent where possible.\n"
    "- Change only explicitly requested elements."
)


def list_prompt_examples(category: str) -> list[PromptTemplateEntry]:
    return list(_PROMPTS_BY_CATEGORY.get(category, tuple()))


def get_prompt_template(category: str, template_id: str | None = None) -> PromptTemplateEntry:
    templates = _PROMPTS_BY_CATEGORY.get(category)
    if not templates:
        raise ValueError(f"Unknown prompt category: {category}")

    normalized_template_id = (template_id or "").strip()
    if normalized_template_id:
        for template in templates:
            if template.id == normalized_template_id:
                return template
    return templates[0]


def build_custom_style_prompt(user_prompt: str, template_id: str | None = None) -> str:
    template = get_prompt_template(PROMPT_CATEGORY_CUSTOM_STYLE, template_id=template_id)
    normalized_user_prompt = (user_prompt or "").strip()
    return _render_provider_prompt(
        provider_template=template.provider_template,
        placeholder="user_prompt",
        user_text=normalized_user_prompt,
    )


def build_photo_edit_prompt(user_instruction: str, template_id: str | None = None) -> str:
    template = get_prompt_template(PROMPT_CATEGORY_PHOTO_EDIT, template_id=template_id)
    normalized_instruction = (user_instruction or "").strip()
    rendered = _render_provider_prompt(
        provider_template=template.provider_template,
        placeholder="user_instruction",
        user_text=normalized_instruction,
    )
    return f"{rendered}\n\n{_STRICT_PRESERVATION_BLOCK}"


def build_refine_prompt(user_edit: str, template_id: str | None = None) -> str:
    template = get_prompt_template(PROMPT_CATEGORY_REFINE, template_id=template_id)
    normalized_edit = (user_edit or "").strip()
    rendered = _render_provider_prompt(
        provider_template=template.provider_template,
        placeholder="user_edit",
        user_text=normalized_edit,
    )
    return f"{rendered}\n\n{_STRICT_PRESERVATION_BLOCK}\n{_STRICT_REFINE_PRESERVATION_BLOCK}"


def _render_provider_prompt(*, provider_template: str, placeholder: str, user_text: str) -> str:
    safe_user_text = user_text.strip()
    if not safe_user_text:
        safe_user_text = "User input is empty. Ask model to keep source unchanged."

    token = "{" + placeholder + "}"
    normalized_template = (provider_template or "").strip()
    if token in normalized_template:
        return normalized_template.replace(token, safe_user_text)
    return f"{normalized_template}\n\nUser input:\n{safe_user_text}"
