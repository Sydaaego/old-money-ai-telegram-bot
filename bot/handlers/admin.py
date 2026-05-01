from __future__ import annotations

from aiogram import F, Router
from aiogram.types import Message

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.services import admin_service, analytics_service, broadcast_service
from app.services.exceptions import InsufficientBalanceError

router = Router(name="admin_handler")


def _is_admin(telegram_id: int | None) -> bool:
    if telegram_id is None:
        return False
    settings = get_settings()
    return telegram_id in settings.admin_telegram_id_set


def _admin_help_text() -> str:
    return (
        "Admin commands:\n"
        "/admin users [limit]\n"
        "/admin user <telegram_id>\n"
        "/admin add <telegram_id> <amount>\n"
        "/admin sub <telegram_id> <amount>\n"
        "/admin block <telegram_id>\n"
        "/admin unblock <telegram_id>\n"
        "/admin gen <telegram_id> [limit]\n"
        "/admin pay <telegram_id> [limit]\n"
        "/broadcast <all|inactive|paid_users> <text>\n"
        "/metrics"
    )


@router.message(F.text.startswith("/admin"))
async def admin_command_handler(message: Message) -> None:
    telegram_user = message.from_user
    if not _is_admin(telegram_user.id if telegram_user else None):
        return

    parts = (message.text or "").strip().split()
    if len(parts) == 1:
        await message.answer(_admin_help_text())
        return

    action = parts[1].lower()

    async with AsyncSessionLocal() as session:
        try:
            if action == "users":
                limit = int(parts[2]) if len(parts) >= 3 else 20
                users = await admin_service.list_users(session=session, limit=limit, offset=0)
                lines = [
                    f"{item.telegram_id} | @{item.username or '-'} | blocked={item.is_blocked}"
                    for item in users
                ]
                await message.answer("Users:\n" + ("\n".join(lines) if lines else "empty"))
                return

            if action == "user" and len(parts) >= 3:
                telegram_id = int(parts[2])
                user = await admin_service.get_user_by_telegram_id(session=session, telegram_id=telegram_id)
                if user is None:
                    await message.answer("User not found")
                    return
                await message.answer(
                    f"User {user.telegram_id}\n"
                    f"id={user.id}\n"
                    f"username=@{user.username or '-'}\n"
                    f"blocked={user.is_blocked}\n"
                    f"created={user.created_at.isoformat()}"
                )
                return

            if action in {"add", "sub"} and len(parts) >= 4:
                telegram_id = int(parts[2])
                amount = int(parts[3])
                if amount <= 0:
                    await message.answer("Amount must be > 0")
                    return
                delta = amount if action == "add" else -amount
                async with session.begin():
                    balance = await admin_service.adjust_user_balance(
                        session=session,
                        telegram_id=telegram_id,
                        delta=delta,
                        actor_telegram_id=telegram_user.id,
                    )
                await message.answer(f"Balance updated: {telegram_id} -> {balance}")
                return

            if action in {"block", "unblock"} and len(parts) >= 3:
                telegram_id = int(parts[2])
                async with session.begin():
                    user = await admin_service.set_user_blocked(
                        session=session,
                        telegram_id=telegram_id,
                        blocked=(action == "block"),
                    )
                if user is None:
                    await message.answer("User not found")
                    return
                await message.answer(f"User {telegram_id} blocked={user.is_blocked}")
                return

            if action == "gen" and len(parts) >= 3:
                telegram_id = int(parts[2])
                limit = int(parts[3]) if len(parts) >= 4 else 15
                items = await admin_service.get_user_generations(
                    session=session,
                    telegram_id=telegram_id,
                    limit=limit,
                )
                if not items:
                    await message.answer("Generations not found")
                    return
                lines = [
                    f"#{item.id} {item.status.value} {item.mode.value} {item.created_at.date()}"
                    for item in items
                ]
                await message.answer("Generation history:\n" + "\n".join(lines))
                return

            if action == "pay" and len(parts) >= 3:
                telegram_id = int(parts[2])
                limit = int(parts[3]) if len(parts) >= 4 else 15
                items = await admin_service.get_user_payments(
                    session=session,
                    telegram_id=telegram_id,
                    limit=limit,
                )
                if not items:
                    await message.answer("Payments not found")
                    return
                lines = [
                    f"#{item.id} {item.provider.value} {item.status.value} {item.amount_rub:.2f}₽"
                    for item in items
                ]
                await message.answer("Payment history:\n" + "\n".join(lines))
                return
        except InsufficientBalanceError as exc:
            await message.answer(str(exc))
            return
        except Exception as exc:
            await message.answer(f"Admin command failed: {exc}")
            return

    await message.answer(_admin_help_text())


@router.message(F.text.startswith("/broadcast "))
async def admin_broadcast_handler(message: Message) -> None:
    telegram_user = message.from_user
    if not _is_admin(telegram_user.id if telegram_user else None):
        return

    raw = (message.text or "").strip()
    parts = raw.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Usage: /broadcast <all|inactive|paid_users> <text>")
        return

    segment = parts[1].strip().lower()
    text = parts[2].strip()
    if not text:
        await message.answer("Message text is empty")
        return

    async with AsyncSessionLocal() as session:
        try:
            async with session.begin():
                broadcast = await broadcast_service.create_broadcast(
                    session=session,
                    segment=segment,
                    message_text=text,
                )
            broadcast_service.enqueue_broadcast_task(broadcast_id=broadcast.id)
            await message.answer(f"Broadcast queued: id={broadcast.id}, segment={broadcast.segment.value}")
        except Exception as exc:
            await message.answer(f"Broadcast failed: {exc}")


@router.message(F.text.startswith("/metrics"))
async def admin_metrics_handler(message: Message) -> None:
    telegram_user = message.from_user
    if not _is_admin(telegram_user.id if telegram_user else None):
        return

    async with AsyncSessionLocal() as session:
        metrics = await analytics_service.get_metrics(session=session)

    templates = metrics.get("most_used_templates") or []
    top_templates_text = "\n".join(
        f"• {item['title']}: {item['count']}" for item in templates[:5]
    ) or "• n/a"
    await message.answer(
        "Metrics:\n"
        f"New users (7d): {metrics['new_users_this_week']}\n"
        f"Revenue total: {metrics['revenue_total_rub']} ₽\n"
        f"Revenue 7d: {metrics['revenue_this_week_rub']} ₽\n"
        f"Failed generations total: {metrics['failed_generations_total']}\n"
        f"Conversion to first payment: {metrics['conversion_to_first_payment_percent']}%\n"
        "Top templates:\n"
        f"{top_templates_text}"
    )
