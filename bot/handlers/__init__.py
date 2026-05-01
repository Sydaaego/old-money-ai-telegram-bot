from __future__ import annotations

from aiogram import Router

from app.bot.handlers.admin import router as admin_router
from app.bot.handlers.menu import router as menu_router
from app.bot.handlers.payments import router as payments_router
from app.bot.handlers.start import router as start_router
from app.bot.handlers.style_prompt import router as style_prompt_router
from app.bot.handlers.template_feedback import router as template_feedback_router


def get_router() -> Router:
    root_router = Router(name="root_router")
    root_router.include_router(start_router)
    root_router.include_router(menu_router)
    root_router.include_router(payments_router)
    root_router.include_router(style_prompt_router)
    root_router.include_router(admin_router)
    root_router.include_router(template_feedback_router)
    return root_router
