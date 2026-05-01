from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class GenerationPackage:
    slug: str
    title: str
    generation_count: int
    price_rub: Decimal
    badge: str | None
    description: str


_PACKAGES: tuple[GenerationPackage, ...] = (
    GenerationPackage(
        slug="starter",
        title="Starter",
        generation_count=10,
        price_rub=Decimal("149.00"),
        badge=None,
        description="10 генераций для быстрых идей и первых результатов.",
    ),
    GenerationPackage(
        slug="plus",
        title="Plus",
        generation_count=30,
        price_rub=Decimal("349.00"),
        badge="Популярный",
        description="30 генераций для регулярной работы с шаблонами и промптами.",
    ),
    GenerationPackage(
        slug="pro",
        title="Pro",
        generation_count=75,
        price_rub=Decimal("749.00"),
        badge=None,
        description="75 генераций для активного использования и экспериментов.",
    ),
)


def list_packages() -> list[GenerationPackage]:
    return list(_PACKAGES)


def get_package(package_slug: str) -> GenerationPackage | None:
    normalized = (package_slug or "").strip().lower()
    if not normalized:
        return None
    for item in _PACKAGES:
        if item.slug == normalized:
            return item
    return None


def serialize_package(item: GenerationPackage) -> dict[str, object]:
    return {
        "slug": item.slug,
        "title": item.title,
        "generation_count": item.generation_count,
        "price_rub": f"{item.price_rub:.2f}",
        "badge": item.badge,
        "description": item.description,
    }


def list_packages_payload() -> list[dict[str, object]]:
    return [serialize_package(item) for item in _PACKAGES]


def resolve_package_by_payment_shape(*, amount_rub: Decimal, generation_count: int) -> GenerationPackage | None:
    for item in _PACKAGES:
        if item.price_rub == amount_rub and item.generation_count == generation_count:
            return item
    return None
