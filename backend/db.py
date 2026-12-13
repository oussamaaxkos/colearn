import os

import psycopg
from psycopg.rows import dict_row


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def init_db():
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS courses (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL
            )
        """)
        conn.execute("ALTER TABLE courses ADD COLUMN IF NOT EXISTS pdf_status TEXT")
        conn.execute("ALTER TABLE courses ADD COLUMN IF NOT EXISTS indexed_chunks INTEGER")
        conn.execute("UPDATE courses SET pdf_status = 'unknown' WHERE pdf_status IS NULL")
        conn.execute("ALTER TABLE courses ALTER COLUMN pdf_status SET DEFAULT 'not_indexed'")
        conn.execute("ALTER TABLE courses ALTER COLUMN pdf_status SET NOT NULL")
        conn.execute("ALTER TABLE courses ALTER COLUMN indexed_chunks SET DEFAULT 0")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id SERIAL PRIMARY KEY,
                course_id INTEGER NOT NULL REFERENCES courses(id),
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                needs_help BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'student'
            )
        """)
        conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)")
        conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS teacher_reply TEXT")
        conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS approved BOOLEAN NOT NULL DEFAULT TRUE")
        conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS ai_answer TEXT")

        # delegation level: copied once from the old review_mode checkbox
        conn.execute("ALTER TABLE courses ADD COLUMN IF NOT EXISTS review_mode BOOLEAN NOT NULL DEFAULT FALSE")
        conn.execute("ALTER TABLE courses ADD COLUMN IF NOT EXISTS level INTEGER")
        conn.execute("UPDATE courses SET level = CASE WHEN review_mode THEN 1 ELSE 3 END WHERE level IS NULL")
        conn.execute("ALTER TABLE courses ALTER COLUMN level SET DEFAULT 3")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id SERIAL PRIMARY KEY,
                kind TEXT NOT NULL,
                message_id INTEGER NOT NULL REFERENCES messages(id),
                actor_id INTEGER NOT NULL REFERENCES users(id),
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        conn.execute("ALTER TABLE events ADD COLUMN IF NOT EXISTS detail TEXT")


def log_event(conn, kind, message_id, user, detail=None):
    conn.execute(
        "INSERT INTO events (kind, message_id, actor_id, detail) VALUES (%s, %s, %s, %s)",
        (kind, message_id, int(user["sub"]), detail),
    )