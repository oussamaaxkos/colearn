import os
import socket
import time
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row


def connect():
    """Connect to Postgres, preferring IPv4 and retrying across resolved IPs on transient errors."""
    dsn = os.environ["DATABASE_URL"]
    host = urlparse(dsn).hostname
    connect_kwargs = {
        "row_factory": dict_row,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    }
    if host:
        try:
            infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
            ipv4_addrs = list(dict.fromkeys(info[4][0] for info in infos))
        except OSError:
            ipv4_addrs = []

        if ipv4_addrs:
            last_err = None
            for attempt in range(2):
                for ipv4 in ipv4_addrs:
                    try:
                        return psycopg.connect(dsn, hostaddr=ipv4, **connect_kwargs)
                    except psycopg.OperationalError as exc:
                        last_err = exc
                if attempt == 0:
                    time.sleep(0.15)
            raise last_err

    return psycopg.connect(dsn, **connect_kwargs)


def run_with_retry(fn, attempts=2):
    """Run a read-only DB callback, retrying on transient OperationalError."""
    for attempt in range(attempts):
        try:
            with connect() as conn:
                return fn(conn)
        except psycopg.OperationalError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1)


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
                sources JSONB NOT NULL DEFAULT '[]'::jsonb,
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
        conn.execute(
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS "
            "sources JSONB NOT NULL DEFAULT '[]'::jsonb"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                course_id INTEGER REFERENCES courses(id),
                title TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        conn.execute(
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS "
            "conversation_id INTEGER REFERENCES conversations(id)"
        )
        conn.execute("""
            WITH legacy_conversations AS (
                SELECT user_id, course_id, MIN(id) AS first_message_id,
                       MIN(created_at) AS created_at, MAX(created_at) AS updated_at
                FROM messages
                WHERE conversation_id IS NULL AND user_id IS NOT NULL
                GROUP BY user_id, course_id
            ),
            created_conversations AS (
                INSERT INTO conversations (user_id, course_id, title, created_at, updated_at)
                SELECT legacy.user_id, legacy.course_id,
                       LEFT(first_message.question, 80),
                       legacy.created_at, legacy.updated_at
                FROM legacy_conversations legacy
                JOIN messages first_message ON first_message.id = legacy.first_message_id
                RETURNING id, user_id, course_id
            )
            UPDATE messages message
            SET conversation_id = conversation.id
            FROM created_conversations conversation
            WHERE message.conversation_id IS NULL
              AND message.user_id = conversation.user_id
              AND message.course_id = conversation.course_id
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_conversation_created "
            "ON messages (conversation_id, created_at, id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_user_updated "
            "ON conversations (user_id, updated_at DESC)"
        )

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