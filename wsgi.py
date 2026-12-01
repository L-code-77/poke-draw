"""WSGI entry point for production servers."""

from server import create_app

app = create_app()
