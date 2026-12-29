"""Compatibility entry for contract examples and earlier test clients."""
from application import create_app
from mock_store import MockError, MockStore

app = create_app()
