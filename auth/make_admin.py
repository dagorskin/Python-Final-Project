import argparse
import asyncio

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from database import create_database_engine
from models import AuthSession, User


async def make_admin(login: str) -> None:
    engine = create_database_engine()
    try:
        async with async_sessionmaker(engine).begin() as session:
            user = await session.scalar(
                select(User).where(User.login == login.strip()).with_for_update()
            )
            if user is None:
                raise SystemExit("Пользователь с таким логином не найден.")
            if user.role == "admin":
                print("Пользователь уже является администратором.")
                return
            user.role = "admin"
            await session.execute(
                delete(AuthSession).where(AuthSession.user_id == user.id)
            )
    finally:
        await engine.dispose()
    print("Роль администратора назначена. Войдите заново.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Назначить администратора учебной платформы."
    )
    parser.add_argument("login", help="Логин зарегистрированного пользователя")
    asyncio.run(make_admin(parser.parse_args().login))
