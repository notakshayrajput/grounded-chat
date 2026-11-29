"""Expose the existing FastAPI routes through Azure Functions."""

import azure.functions as func

from api import app as fastapi_app

# /chat uses the API's existing Bearer key, configured with API_ACCESS_KEY.
app = func.AsgiFunctionApp(app=fastapi_app, http_auth_level=func.AuthLevel.ANONYMOUS)
