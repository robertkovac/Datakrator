"""Datakrator – the PostgreSQL and MariaDB databases of the tests (GitHub Actions: the service containers of the
workflow; also by hand). Waits until the servers answer, then makes what the tests expect:

    PostgreSQL  localhost:5432  postgres / postgres   databases dbw, dbw2
    MariaDB     localhost:3306  dbw / dbw             databases dbw, dbw2 (all rights, like the test machine)

    python tools/ci/setup_test_dbs.py [--root-password root]
"""
from __future__ import annotations

import argparse
import sys
import time


def wait(what, fn, seconds=90):
    last = None
    for _ in range(seconds):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1)
    raise SystemExit(f"{what} does not answer: {last}")


def postgres():
    import psycopg2

    def conn():
        return psycopg2.connect(host="localhost", port=5432, user="postgres", password="postgres", dbname="postgres", connect_timeout=3)
    c = wait("PostgreSQL", conn)
    c.autocommit = True
    cur = c.cursor()
    for db in ("dbw", "dbw2"):
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db,))
        if not cur.fetchone():
            cur.execute(f'CREATE DATABASE "{db}"')
    cur.execute("SELECT version()")
    print("PostgreSQL:", cur.fetchone()[0].split(" on ")[0], "– dbw, dbw2")
    c.close()


def mariadb(root_password):
    import pymysql

    def conn():
        return pymysql.connect(host="127.0.0.1", port=3306, user="root", password=root_password, connect_timeout=3)
    c = wait("MariaDB", conn)
    cur = c.cursor()
    for db in ("dbw", "dbw2"):
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}` CHARACTER SET utf8mb4")
    for host in ("localhost", "%"):
        cur.execute(f"CREATE USER IF NOT EXISTS 'dbw'@'{host}' IDENTIFIED BY 'dbw'")
        cur.execute(f"GRANT ALL PRIVILEGES ON *.* TO 'dbw'@'{host}' WITH GRANT OPTION")
    cur.execute("FLUSH PRIVILEGES")
    cur.execute("SELECT version()")
    print("MariaDB:", cur.fetchone()[0], "– dbw, dbw2, user dbw")
    c.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root-password", default="root")
    ap.add_argument("--only", choices=["postgres", "mariadb"], default=None)
    a = ap.parse_args()
    if a.only in (None, "postgres"):
        postgres()
    if a.only in (None, "mariadb"):
        mariadb(a.root_password)
    sys.exit(0)
