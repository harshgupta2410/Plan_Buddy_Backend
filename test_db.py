from sqlalchemy import text

from app.core.database import engine


def main() -> None:
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version()")).scalar_one()
    print("Database connected successfully!")
    print(version)


if __name__ == "__main__":
    main()
