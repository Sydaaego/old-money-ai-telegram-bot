from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, false, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import BaseModel

if TYPE_CHECKING:
    from app.db.models.generation import Generation
    from app.db.models.template_category import TemplateCategory


class Template(BaseModel):
    __tablename__ = "templates"

    category_id: Mapped[int] = mapped_column(
        ForeignKey("template_categories.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    preview_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    prompt_template: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )
    is_featured: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    max_photos: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    category: Mapped[TemplateCategory] = relationship(back_populates="templates")
    generations: Mapped[list[Generation]] = relationship(back_populates="template")

