#!/usr/bin/env python3
import sqlite3
import psycopg2

def main():
    sqlite_db = sqlite3.connect('research_rag.db')
    sqlite_db.row_factory = sqlite3.Row
    cur = sqlite_db.cursor()

    pg_db = psycopg2.connect(
        host="34.21.183.162",
        database="research_rag",
        user="research",
        password="research-pass-2025"
    )
    pg_db.autocommit = True
    pcur = pg_db.cursor()

    pcur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY, email VARCHAR(255) UNIQUE NOT NULL,
        full_name VARCHAR(255), password_hash VARCHAR(255),
        is_admin BOOLEAN DEFAULT FALSE, is_active BOOLEAN DEFAULT TRUE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)
    """)
    pcur.execute("""
    CREATE TABLE IF NOT EXISTS research_topics (
        id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id),
        title VARCHAR(255), description TEXT, review TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)
    """)
    pcur.execute("""
    CREATE TABLE IF NOT EXISTS reading_list_items (
        id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id),
        topic_id INTEGER REFERENCES research_topics(id),
        provider VARCHAR(100), provider_id VARCHAR(255), title VARCHAR(500),
        abstract TEXT, year VARCHAR(20), authors TEXT, url TEXT, venue VARCHAR(255),
        relevance_score FLOAT, citation_bibtex TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)
    """)

    cur.execute("SELECT * FROM users")
    for u in cur.fetchall():
        pcur.execute("INSERT INTO users VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
            (u['id'], u['email'], u['full_name'], u['password_hash'],
             bool(u['is_admin']), bool(u['is_active']), u['created_at']))
    print("Users migrated")

    cur.execute("SELECT * FROM research_topics")
    for t in cur.fetchall():
        pcur.execute("INSERT INTO research_topics VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
            (t['id'], t['user_id'], t['title'], t['description'], t['review'], t['created_at']))
    print("Topics migrated")

    sqlite_db.close()
    pg_db.close()
    print("Done!")

if __name__ == "__main__":
    main()