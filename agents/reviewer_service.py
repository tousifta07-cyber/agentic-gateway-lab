"""Entry point for the reviewer agent service:  uvicorn agents.reviewer_service:app --port 8001"""
from .a2a import create_app

app = create_app()
