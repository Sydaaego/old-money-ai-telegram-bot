from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WebAppTemplateDefinition:
    slug: str
    title: str
    description: str
    preview_url: str
    generation_prompt_template: str
    requires_photo: bool
    max_photos: int
    category: str
    sort_order: int


_TEMPLATE_DEFINITIONS: tuple[WebAppTemplateDefinition, ...] = (
    WebAppTemplateDefinition(
        slug="old-money",
        title="Old Money",
        description="Classic aristocratic portrait with refined restraint and timeless elegance.",
        preview_url="/webapp/assets/previews/old-money.svg",
        generation_prompt_template=(
            "Create a premium old-money portrait from this source photo. Keep facial identity accurate. "
            "Use tailored wardrobe styling, polished grooming, subtle beige and graphite palette, "
            "soft editorial lighting, realistic skin texture, and luxury magazine composition."
        ),
        requires_photo=True,
        max_photos=1,
        category="Old Money",
        sort_order=10,
    ),
    WebAppTemplateDefinition(
        slug="vintage-film",
        title="Vintage Film",
        description="Warm nostalgic analog look with natural grain and cinematic color roll-off.",
        preview_url="/webapp/assets/previews/vintage-film.svg",
        generation_prompt_template=(
            "Transform the source photo into a vintage film portrait. Keep identity and facial structure. "
            "Add authentic film grain, warm highlights, gentle contrast, slightly faded blacks, "
            "and natural handheld cinematic framing with realistic detail."
        ),
        requires_photo=True,
        max_photos=1,
        category="Vintage Film",
        sort_order=20,
    ),
    WebAppTemplateDefinition(
        slug="cinematic",
        title="Cinematic",
        description="High-drama visual storytelling with rich depth and film-production lighting.",
        preview_url="/webapp/assets/previews/cinematic.svg",
        generation_prompt_template=(
            "Create a cinematic portrait from the source image while preserving identity. "
            "Use dramatic key light, controlled shadows, depth, premium color grading, "
            "realistic skin detail, and composition suitable for a movie poster close-up."
        ),
        requires_photo=True,
        max_photos=1,
        category="Cinematic",
        sort_order=30,
    ),
    WebAppTemplateDefinition(
        slug="luxury-portrait",
        title="Luxury Portrait",
        description="Studio-quality premium beauty portrait with clean light and high-end finish.",
        preview_url="/webapp/assets/previews/luxury-portrait.svg",
        generation_prompt_template=(
            "Generate a luxury studio portrait from the source photo. Keep identity unchanged. "
            "Use smooth but realistic skin rendering, elegant lighting setup, premium fashion styling, "
            "subtle gold accents, and social-media-ready composition."
        ),
        requires_photo=True,
        max_photos=1,
        category="Luxury Portrait",
        sort_order=40,
    ),
    WebAppTemplateDefinition(
        slug="fashion-editorial",
        title="Fashion Editorial",
        description="Bold editorial aesthetics with confident framing and magazine-ready styling.",
        preview_url="/webapp/assets/previews/fashion-editorial.svg",
        generation_prompt_template=(
            "Turn the source photo into a fashion editorial portrait. Preserve identity. "
            "Apply high-fashion mood, strong composition, confident pose interpretation, "
            "premium wardrobe cues, modern magazine-grade retouching, and realistic output quality."
        ),
        requires_photo=True,
        max_photos=1,
        category="Fashion Editorial",
        sort_order=50,
    ),
    WebAppTemplateDefinition(
        slug="retro-postcard",
        title="Retro Postcard",
        description="Colorful nostalgic postcard vibe with playful travel-era charm.",
        preview_url="/webapp/assets/previews/retro-postcard.svg",
        generation_prompt_template=(
            "Create a retro postcard style portrait from the source image while preserving identity. "
            "Use cheerful vintage palette, subtle print texture, travel-era framing, soft vignette, "
            "and realistic portrait quality suitable for social posting."
        ),
        requires_photo=True,
        max_photos=1,
        category="Retro Postcard",
        sort_order=60,
    ),
)


def list_webapp_templates() -> list[WebAppTemplateDefinition]:
    return sorted(_TEMPLATE_DEFINITIONS, key=lambda item: item.sort_order)


def get_webapp_template_by_slug(slug: str) -> WebAppTemplateDefinition | None:
    normalized = (slug or "").strip().lower()
    if not normalized:
        return None
    for template in _TEMPLATE_DEFINITIONS:
        if template.slug == normalized:
            return template
    return None
