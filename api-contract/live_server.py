"""Optional Uvicorn entry point with no fixtures, demo state or pilot routes."""
from application import create_app

app = create_app(include_demo=False)
