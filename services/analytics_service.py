from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import GenerationStatus, PaymentStatus
from app.db.models.generation import Generation
from app.db.models.payment import Payment
from app.db.models.template import Template
from app.db.models.user import User
from app.services.webapp_templates import list_webapp_templates


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def get_metrics(session: AsyncSession) -> dict[str, object]:
    now = _now_utc()
    week_ago = now - timedelta(days=7)
    two_weeks_ago = now - timedelta(days=14)

    total_users = int(await session.scalar(select(func.count(User.id))) or 0)
    new_users_this_week = int(
        await session.scalar(select(func.count(User.id)).where(User.created_at >= week_ago)) or 0
    )

    revenue_total = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount_rub), 0)).where(Payment.status == PaymentStatus.SUCCEEDED)
    )
    revenue_this_week = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount_rub), 0)).where(
            Payment.status == PaymentStatus.SUCCEEDED,
            Payment.paid_at >= week_ago,
        )
    )

    paid_users_count = int(
        await session.scalar(
            select(func.count(distinct(Payment.user_id))).where(Payment.status == PaymentStatus.SUCCEEDED)
        )
        or 0
    )
    conversion_to_first_payment = (paid_users_count / total_users * 100.0) if total_users else 0.0

    generations_per_day_stmt = (
        select(
            func.date(Generation.created_at).label("day"),
            func.count(Generation.id).label("count"),
        )
        .where(Generation.created_at >= two_weeks_ago)
        .group_by("day")
        .order_by("day")
    )
    generations_per_day_rows = list((await session.execute(generations_per_day_stmt)).all())
    generations_per_day = [
        {"date": str(row.day), "count": int(row.count)}
        for row in generations_per_day_rows
    ]

    failed_generations_total = int(
        await session.scalar(
            select(func.count(Generation.id)).where(Generation.status == GenerationStatus.FAILED)
        )
        or 0
    )
    failed_generations_week = int(
        await session.scalar(
            select(func.count(Generation.id)).where(
                Generation.status == GenerationStatus.FAILED,
                Generation.created_at >= week_ago,
            )
        )
        or 0
    )

    top_templates_db_stmt = (
        select(Template.slug, Template.title, func.count(Generation.id).label("count"))
        .join(Generation, Generation.template_id == Template.id)
        .group_by(Template.slug, Template.title)
        .order_by(func.count(Generation.id).desc())
        .limit(10)
    )
    top_templates_db_rows = list((await session.execute(top_templates_db_stmt)).all())
    template_counter: defaultdict[str, int] = defaultdict(int)
    template_titles: dict[str, str] = {}
    for row in top_templates_db_rows:
        slug = str(row.slug)
        template_counter[slug] += int(row.count)
        template_titles[slug] = str(row.title)

    for template in list_webapp_templates():
        count_stmt = select(func.count(Generation.id)).where(
            Generation.prompt_text.ilike(f"[webapp_template_slug:{template.slug}]%"),
        )
        count = int(await session.scalar(count_stmt) or 0)
        if count <= 0:
            continue
        template_counter[template.slug] += count
        template_titles[template.slug] = template.title

    most_used_templates = [
        {
            "slug": slug,
            "title": template_titles.get(slug) or slug,
            "count": count,
        }
        for slug, count in sorted(template_counter.items(), key=lambda item: item[1], reverse=True)[:10]
    ]

    return {
        "new_users_this_week": new_users_this_week,
        "revenue_total_rub": f"{Decimal(revenue_total or 0):.2f}",
        "revenue_this_week_rub": f"{Decimal(revenue_this_week or 0):.2f}",
        "most_used_templates": most_used_templates,
        "generations_per_day": generations_per_day,
        "failed_generations_total": failed_generations_total,
        "failed_generations_this_week": failed_generations_week,
        "conversion_to_first_payment_percent": round(conversion_to_first_payment, 2),
        "paid_users_total": paid_users_count,
        "users_total": total_users,
    }
