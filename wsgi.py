"""WSGI entry point for production servers."""

from server import create_app, load_local_environment

load_local_environment()
app = create_app()
