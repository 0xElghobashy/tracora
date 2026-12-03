from .db.database import Database


def cleanup_old_records(database: Database, days: int = 30) -> int:
    return database.cleanup(days=days)
