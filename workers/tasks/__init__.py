"""Celery task modules."""

from app.workers.tasks.generation import process_generation
from app.workers.tasks.system import ping

__all__ = ["ping", "process_generation"]
