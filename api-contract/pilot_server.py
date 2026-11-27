"""ARCHIVE ONLY: explicit fixed-sample SQLite pilot for historical reproducibility."""
from mock_api import create_app
from real_api import LiveStore

app=create_app(live_store=LiveStore())
