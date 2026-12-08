from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import ColumnElement, and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import AuthSession, User

from .schemas import (
    ChangePasswordInput,
    LoginInput,
    RefreshInput,
    RegisterInput,
    TokenPair,
    UserProfile,
)
from .security import hash_password, issue_tokens, token_digest, verify_password

router = APIRouter()
Db = Annotated[AsyncSession, Depends(get_session)]
Bearer = Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def active_access_token(token: str) -> ColumnElement[bool]:
    return and_(
        AuthSession.access_token_hash == token_digest(token),
        AuthSession.access_expires_at > func.clock_timestamp(),
    )


async def get_current_user(bearer: Bearer, db: Db) -> User:
    user = await db.scalar(
        select(User).join(AuthSession).where(active_access_token(bearer.credentials))
    )
    if user is None:
        raise unauthorized()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required",
        )
    return user


async def lock_token_session(
    db: AsyncSession, token_filter: ColumnElement[bool]
) -> tuple[User, AuthSession]:
    # Lock the owner first, then check the token again: another request may have
    # rotated or revoked this session while we were waiting for the lock.
    user = await db.scalar(
        select(User).join(AuthSession).where(token_filter).with_for_update(of=User)
    )
    if user is None:
        raise unauthorized()
    auth_session = await db.scalar(
        select(AuthSession).where(AuthSession.user_id == user.id, token_filter)
    )
    if auth_session is None:
        raise unauthorized()
    return user, auth_session


async def save_tokens(
    db: AsyncSession, auth_session: AuthSession, response: Response
) -> TokenPair:
    access, refresh = issue_tokens(auth_session)
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return TokenPair(access_token=access, refresh_token=refresh)


@router.post(
    "/auth/register", response_model=UserProfile, status_code=201, tags=["auth"]
)
async def register(data: RegisterInput, db: Db) -> User:
    statement = (
        insert(User)
        .values(
            login=data.login,
            first_name=data.first_name,
            last_name=data.last_name,
            password_hash=await hash_password(data.password.get_secret_value()),
            role="student",
        )
        .on_conflict_do_nothing(index_elements=[User.login])
        .returning(User)
    )
    user = await db.scalar(statement)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Login already in use"
        )
    await db.commit()
    return user


@router.post("/auth/login", tags=["auth"])
async def login(data: LoginInput, db: Db, response: Response) -> TokenPair:
    user = await db.scalar(
        select(User).where(User.login == data.login).with_for_update()
    )
    stored_hash = user.password_hash if user is not None else None
    valid_password = await verify_password(
        data.password.get_secret_value(), stored_hash
    )
    if user is None or not valid_password:
        raise unauthorized()
    await db.execute(
        delete(AuthSession).where(
            AuthSession.user_id == user.id,
            AuthSession.refresh_expires_at <= func.clock_timestamp(),
        )
    )
    auth_session = AuthSession(user_id=user.id)
    db.add(auth_session)
    return await save_tokens(db, auth_session, response)


@router.post("/auth/refresh", tags=["auth"])
async def refresh(data: RefreshInput, db: Db, response: Response) -> TokenPair:
    token_filter = and_(
        AuthSession.refresh_token_hash
        == token_digest(data.refresh_token.get_secret_value()),
        AuthSession.refresh_expires_at > func.clock_timestamp(),
    )
    _, auth_session = await lock_token_session(db, token_filter)
    return await save_tokens(db, auth_session, response)


@router.post("/auth/change-password", status_code=204, tags=["auth"])
async def change_password(
    data: ChangePasswordInput, bearer: Bearer, db: Db
) -> Response:
    user, _ = await lock_token_session(db, active_access_token(bearer.credentials))
    if not await verify_password(
        data.current_password.get_secret_value(), user.password_hash
    ):
        raise unauthorized()
    user.password_hash = await hash_password(data.new_password.get_secret_value())
    await db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/me", response_model=UserProfile, tags=["auth"])
async def my_profile(user: CurrentUser) -> User:
    return user


@router.get(
    "/admin/users/{user_id}",
    response_model=UserProfile,
    dependencies=[Depends(require_admin)],
    tags=["admin"],
)
async def user_profile(
    user_id: Annotated[int, Path(ge=1, le=2_147_483_647)], db: Db
) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    return user
