"""Dashboard routes: page rendering, status API, and WebSocket."""

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from server.auth import get_current_user, decode_token
from server.websocket_hub import ConnectionManager

router = APIRouter(tags=["dashboard"])

# Templates are configured in app.py; we re-create a reference here.
# The actual templates directory is set when the app mounts.
templates: Jinja2Templates = None  # Will be injected from app.py
manager: ConnectionManager = None  # Will be injected from app.py


def configure(tmpl: Jinja2Templates, mgr: ConnectionManager):
    """Called from app.py to inject shared objects."""
    global templates, manager
    templates = tmpl
    manager = mgr


# ── Page Routes (no auth required for landing/login) ──────────────

@router.get("/", include_in_schema=False)
async def root():
    """Redirect root to landing page."""
    return RedirectResponse(url="/landing")


@router.get("/landing", response_class=HTMLResponse)
async def landing_page(request: Request):
    """Render the public landing page."""
    return templates.TemplateResponse(request=request, name="landing.html")


@router.get("/architecture", response_class=HTMLResponse)
async def architecture_page(request: Request):
    """Render the dedicated System Architecture page."""
    return templates.TemplateResponse(request=request, name="architecture.html")


@router.get("/methodology", response_class=HTMLResponse)
async def methodology_page(request: Request):
    """Render the dedicated RF Physics & ML Methodology page."""
    return templates.TemplateResponse(request=request, name="methodology.html")


@router.get("/docs", response_class=HTMLResponse)
async def docs_page(request: Request):
    """Render the dedicated Setup, Edge Collectors & API Docs page."""
    return templates.TemplateResponse(request=request, name="docs.html")


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    """Render the login page (no auth required)."""
    return templates.TemplateResponse(request=request, name="login.html")


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request):
    """
    Render the dashboard page.
    Checks auth via cookie; redirects to /login if not authenticated.
    """
    token = request.cookies.get("access_token")
    if not token:
        return RedirectResponse(url="/login")
    try:
        user = decode_token(token)
    except Exception:
        return RedirectResponse(url="/login")
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "username": user.get("sub", "user"),
            "user_role": user.get("role", "user"),
        },
    )


# ── API ────────────────────────────────────────────────────────────

@router.get("/api/status")
async def get_dashboard_status():
    """Return the current full DashboardState as JSON."""
    from server.app import get_current_dashboard_state
    state = get_current_dashboard_state()
    return state.model_dump(mode="json")


# ── WebSocket ──────────────────────────────────────────────────────

@router.websocket("/ws/dashboard")
async def websocket_dashboard(websocket: WebSocket):
    """WebSocket endpoint for real-time dashboard updates."""
    await manager.connect(websocket)
    try:
        while True:
            # Keep connection alive; client can send pings
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
