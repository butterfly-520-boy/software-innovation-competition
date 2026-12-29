"""Local API entry: dynamic MySQL/Redis routes plus isolated demonstration endpoints."""
from application import RedactJdCallback, create_app


# The existing development endpoint supports explicit mode switching in Android.
app = create_app()
