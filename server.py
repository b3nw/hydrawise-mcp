"""Hydrawise MCP Light Server.

A lightweight MCP server for querying Hunter Hydrawise irrigation controllers
via the Hydrawise REST API v1.6.
"""

import json
import os

import httpx
from dotenv import load_dotenv
from fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.routing import Mount, Route
from starlette.responses import JSONResponse

load_dotenv()

VERSION = "1.0.0"

HYDRAWISE_API_KEY = os.getenv("HYDRAWISE_API_KEY", "")
HYDRAWISE_API_BASE = os.getenv(
    "HYDRAWISE_API_BASE", "https://api.hydrawise.com/api/v1"
)
ALLOW_WRITES = os.getenv("HYDRAWISE_ALLOW_WRITES", "false").lower() == "true"

WRITE_ENDPOINTS = ["setzone.php"]

API_DOCS = """
# Hydrawise REST API v1.6 Reference

Base URL: https://api.hydrawise.com/api/v1/
All endpoints use HTTP GET with query parameters. Authentication via api_key is handled automatically.

## Safety Levels
- READ (default): statusschedule.php, customerdetails.php
- WRITE: Requires HYDRAWISE_ALLOW_WRITES=true — setzone.php (run/stop/suspend zones)

## Endpoints

### statusschedule.php — Zone Watering Schedules
Parameters:
  controller_id (optional): Required when account has multiple controllers.
Response fields:
  message (string): Status message
  nextpoll (integer): Seconds until next recommended poll
  time (integer): UNIX epoch
  relays (array): Zone list with watering details
    - relay_id (integer): Unique zone ID
    - relay (integer): Physical zone number
    - name (string): Zone name
    - timestr (string): Next watering time (friendly format)
    - time (integer): Seconds until next run (1 = currently running)
    - run (string): Next run duration in seconds (or seconds remaining if active)
    - master (integer, optional): Master zone number
    - master_timer (integer, optional): Zone delay if master configured
  sensors (array): Configured sensors
    - input (integer): 0 = first sensor port
    - type (integer): 1 = Rain sensor, 2 = Flow meter

### customerdetails.php — Account & Controller Details
Parameters: (none beyond api_key)
Response fields:
  controller_id (integer): Current active controller ID
  customer_id (integer): Customer ID
  current_controller (string): Name of current active controller
  controllers (array):
    - name (string): Controller name
    - serial_number (string): Serial number
    - controller_id (integer): Unique controller ID

### setzone.php — Manual Zone Control (WRITE)
Parameters:
  action (required): One of the following:
    "run" — Run a zone
      relay_id: Zone ID
      period_id: 999
      custom: Seconds to run
    "stop" — Stop a zone
      relay_id: Zone ID
    "stopall" — Stop all running zones
    "runall" — Run all zones
      period_id: 999
      custom: Seconds to run
    "suspend" — Suspend a zone
      relay_id: Zone ID
      period_id: 999
      custom: UNIX epoch to suspend until
    "suspendall" — Suspend all zones
      period_id: 999
      custom: UNIX epoch to suspend until
  controller_id (optional): Required for multi-controller accounts
Response fields:
  message (string): Status information
  message_type (string): "error" or "info"
"""


class HydrawiseClient:
    """HTTP client for the Hydrawise REST API."""

    def __init__(self, api_key: str, base_url: str):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(timeout=30.0)

    def _is_write(self, endpoint: str) -> bool:
        return any(endpoint.rstrip("/").endswith(w) for w in WRITE_ENDPOINTS)

    def request(
        self, endpoint: str, params: dict | None = None
    ) -> dict:
        if not endpoint.startswith("/"):
            endpoint = f"/{endpoint}"

        if self._is_write(endpoint) and not ALLOW_WRITES:
            return {
                "status": "BLOCKED",
                "reason": (
                    "WRITE operation blocked. setzone.php modifies zone state. "
                    "Set HYDRAWISE_ALLOW_WRITES=true to enable."
                ),
                "endpoint": endpoint,
            }

        query = {"api_key": self.api_key}
        if params:
            query.update(params)

        try:
            response = self.client.get(
                f"{self.base_url}{endpoint}", params=query
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            return {
                "status": "ERROR",
                "code": e.response.status_code,
                "message": f"HTTP {e.response.status_code}: {e.response.text[:500]}",
            }
        except httpx.HTTPError as e:
            return {"status": "ERROR", "message": f"HTTP error: {e}"}
        except json.JSONDecodeError:
            return {"status": "ERROR", "message": "Invalid JSON response from API"}

    def close(self):
        self.client.close()


client = HydrawiseClient(HYDRAWISE_API_KEY, HYDRAWISE_API_BASE)
mcp = FastMCP("hydrawise")


# --- MCP Resources ---


@mcp.resource("hydrawise://api-reference")
def get_api_docs() -> str:
    """Returns the Hydrawise REST API v1.6 documentation."""
    return API_DOCS


# --- MCP Tools ---


@mcp.tool()
def get_customer_details() -> str:
    """Get account details and list all controllers.

    Returns controller names, serial numbers, IDs, and the currently
    active controller for the account.
    """
    result = client.request("/customerdetails.php")
    return json.dumps(result, indent=2)


@mcp.tool()
def get_watering_schedule(controller_id: int | None = None) -> str:
    """Get zone watering schedules and sensor information.

    Returns all zones with their next watering times, run durations,
    and sensor data for the specified (or default) controller.

    Args:
        controller_id: Controller ID (required for multi-controller accounts)
    """
    params = {}
    if controller_id is not None:
        params["controller_id"] = str(controller_id)

    result = client.request("/statusschedule.php", params)
    return json.dumps(result, indent=2)


@mcp.tool()
def hydrawise_api(endpoint: str, params: str = "{}") -> str:
    """Execute a raw Hydrawise API call.

    Use the 'hydrawise://api-reference' resource for endpoint documentation.
    Safety controls apply: setzone.php is blocked unless HYDRAWISE_ALLOW_WRITES=true.

    Args:
        endpoint: API endpoint (e.g., 'statusschedule.php', 'setzone.php')
        params: JSON string of query parameters (api_key is added automatically)
    """
    try:
        parsed = json.loads(params) if params else {}
    except json.JSONDecodeError as e:
        return json.dumps({"status": "ERROR", "message": f"Invalid JSON params: {e}"})

    result = client.request(endpoint, parsed)
    return json.dumps(result, indent=2)


# --- Health Check & App ---


async def live(request):
    """Lightweight liveness probe without upstream API calls."""
    return JSONResponse({"status": "ok", "version": VERSION})


async def health(request):
    """Health check endpoint."""
    if not HYDRAWISE_API_KEY:
        return JSONResponse(
            {"status": "unhealthy", "version": VERSION, "reason": "Missing API key"},
            status_code=503,
        )

    result = client.request("/customerdetails.php")
    if "customer_id" in result:
        return JSONResponse({
            "status": "ok",
            "version": VERSION,
            "mode": "WRITE" if ALLOW_WRITES else "READ",
        })

    return JSONResponse(
        {
            "status": "unhealthy",
            "version": VERSION,
            "reason": result.get("message", "API check failed"),
        },
        status_code=503,
    )


def create_app() -> Starlette:
    """Create the ASGI application."""
    mcp_app = mcp.http_app()
    return Starlette(
        routes=[
            Route("/live", live, methods=["GET"]),
            Route("/health", health, methods=["GET"]),
            Mount("/", app=mcp_app),
        ],
        lifespan=mcp_app.lifespan,
    )


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(create_app(), host="0.0.0.0", port=port)
