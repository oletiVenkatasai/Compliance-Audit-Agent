"""Database initialization CLI script: creates database (if needed) and all tables."""

import argparse
import sys

from app.database import create_all_tables, ensure_database_exists, verify_mysql_connection


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Initialize MySQL database and create Compliance & Audit Agent tables."
    )
    parser.add_argument(
        "--skip-create-db",
        action="store_true",
        help="Skip CREATE DATABASE IF NOT EXISTS (use if database already exists).",
    )
    args = parser.parse_args()

    if not args.skip_create_db:
        print("Ensuring target MySQL database exists...")
        ensure_database_exists()

    print("Creating SQLAlchemy tables...")
    tables = create_all_tables()
    status = verify_mysql_connection()
    if status.get("status") != "connected":
        print(f"MySQL verification failed: {status.get('error')} - {status.get('detail')}")
        return 1

    print(
        f"Connected to MySQL {status['mysql_version']} on "
        f"{status['host']}:{status['port']}/{status['database']}."
    )
    print(f"Initialized {len(tables)} tables: {', '.join(tables)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
