"""Prepare a clean database inside the verified disposable PostgreSQL service."""

import os
import socket

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url


TEST_DATABASE = "food_ordering_ci"
MIGRATION_DATABASE = "food_ordering_migration_ci"
TEST_PORT = 55432
TEST_USER = "food_ordering_test_user"


def main() -> None:
    url = make_url(os.environ["TEST_DATABASE_URL"])
    if (
        url.host != "127.0.0.1"
        or url.port != TEST_PORT
        or url.database != TEST_DATABASE
        or url.username != TEST_USER
        or not socket.getaddrinfo("127.0.0.1", TEST_PORT, type=socket.SOCK_STREAM)
    ):
        raise SystemExit("Disposable PostgreSQL identity check failed.")

    with psycopg.connect(
        host="127.0.0.1",
        port=TEST_PORT,
        dbname=TEST_DATABASE,
        user=TEST_USER,
        password=os.environ["POSTGRES_TEST_PASSWORD"],
        autocommit=True,
    ) as connection:
        identity = connection.execute("SELECT current_database()").fetchone()
        if identity != (TEST_DATABASE,):
            raise SystemExit("Disposable PostgreSQL identity check failed.")
        exists = connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (MIGRATION_DATABASE,)
        ).fetchone()
        if not exists:
            connection.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(MIGRATION_DATABASE))
            )


if __name__ == "__main__":
    main()
