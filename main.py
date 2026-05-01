from fastapi import FastAPI

from app.api.main import create_api_app

app: FastAPI = create_api_app()

__all__ = ["app", "create_api_app"]
