"""Authentication routes: login, register, current user."""

from fastapi import APIRouter, Depends, HTTPException, status, Response
from sqlalchemy.orm import Session

from server.database import get_db, User
from server.auth import (
    hash_password,
    verify_password,
    create_access_token,
    get_current_user,
)
from server.models import LoginRequest, RegisterRequest, TokenResponse

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
@router.post("/auth/login", response_model=TokenResponse)
async def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """Authenticate a user and return a JWT. Also sets an httpOnly cookie."""
    user = db.query(User).filter(User.username == body.username).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    token = create_access_token({"sub": user.username, "role": user.role})

    # Set cookie so the dashboard page can authenticate via cookie
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=3600,
    )

    return TokenResponse(
        access_token=token,
        username=user.username,
        role=user.role,
    )


@router.post("/register", response_model=TokenResponse)
@router.post("/auth/register", response_model=TokenResponse)
async def register(body: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    """Register a new user account."""
    existing = db.query(User).filter(User.username == body.username).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already exists",
        )

    user = User(
        username=body.username,
        password_hash=hash_password(body.password),
        role="user",  # Self-registration is strictly Viewer-only
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token({"sub": user.username, "role": user.role})

    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=3600,
    )

    return TokenResponse(
        access_token=token,
        username=user.username,
        role=user.role,
    )


@router.post("/logout")
@router.post("/auth/logout")
async def logout(response: Response):
    """Clear the httpOnly access_token cookie on logout."""
    response.delete_cookie(key="access_token", path="/", samesite="lax")
    return {"status": "logged_out"}


@router.get("/me")
async def get_me(current_user: dict = Depends(get_current_user)):
    """Return the currently authenticated user's info."""
    return {"username": current_user["username"], "role": current_user["role"]}
