#!/usr/bin/env python3
import sqlite3
import psycopg2
import sys

def migrate():
    # Connect to local SQLite
    sqlite_conn = sqlite3.connect('research_rag.db')
    sqlite_conn.row_factory = sqlite3.Row
    cursor = sqlite_conn.cursor()

    # Connect to Cloud SQL via Cloud SQL Auth Proxy or direct
    # Using Unix socket for Cloud SQL connection
    pg_conn = psycopg2.connect(
        host="/cloudsql/project-121-495009:asia-southeast1:research-db",
        database="research_rag",
        user="research",
        password="research-pass-2025"
    )
    pg_conn.autocommit = True
    pg_cursor = pg_conn.cursor()

    # Create tables
    pg_cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        email VARCHAR(255) UNIQUE NOT NULL,
        full_name VARCHAR(255),
        password_hash VARCHAR(255),
        is_admin BOOLEAN DEFAULT FALSE,
        is_active BOOLEAN DEFAULT TRUE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    pg_cursor.execute("""
    CREATE TABLE IF NOT EXISTS research_topics (
        id INTEGER PRIMARY KEY,
        user_id INTEGER REFERENCES users(id),
        title VARCHAR(255),
        description TEXT,
        review TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    pg_cursor.execute("""
    CREATE TABLE IF NOT EXISTS reading_list_items (
        id INTEGER PRIMARY KEY,
        user_id INTEGER REFERENCES users(id),
        topic_id INTEGER REFERENCES research_topics(id),
        provider VARCHAR(100),
        provider_id VARCHAR(255),
        title VARCHAR(500),
        abstract TEXT,
        year VARCHAR(20),
        authors TEXT,
        url TEXT,
        venue VARCHAR(255),
        relevance_score FLOAT,
        citation_bibtex TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # Migrate users
    cursor.execute("SELECT * FROM users")
    for user in cursor.fetchall():
        pg_cursor.execute("""
            INSERT INTO users (id, email, full_name, password_hash, is_admin, is_active, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
        """, (user['id'], user['email'], user['full_name'], user['password_hash'],
              bool(user['is_admin']), bool(user['is_active']), user['created_at']))
        print(f"Migrated user: {user['email']}")

    # Migrate topics
    cursor.execute("SELECT * FROM research_topics")
    for topic in cursor.fetchall():
        pg_cursor.execute("""
            INSERT INTO research_topics (id, user_id, title, description, review, created_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
        """, (topic['id'], topic['user_id'], topic['title'], topic['description'],
              topic['review'], topic['created_at']))
        print(f"Migrated topic: {topic['title']}")

    # Migrate reading items
    cursor.execute("SELECT * FROM reading_list_items")
    for item in cursor.fetchall():
        pg_cursor.execute("""
            INSERT INTO reading_list_items (id, user_id, topic_id, provider, provider_id, title, abstract, year, authors, url, venue, relevance_score, citation_bibtex, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
        """, (item['id'], item['user_id'], item['topic_id'], item['provider'], item['provider_id'],
              item['title'], item['abstract'], item['year'], item['authors'], item['url'],
              item['venue'], item['relevance_score'], item['citation_bibtex'], item['created_at']))
        print(f"Migrated reading item: {item['title']}")

    sqlite_conn.close()
    pg_conn.close()
    print("\nMigration complete!")

if __name__ == "__main__":
    migrate()