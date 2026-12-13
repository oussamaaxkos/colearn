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
        """);

        conn.execute(""" 
            CREATE TABLE IF NOT EXISTS messages (
                id SERIAL PRIMARY KEY,
                course_id INTEGER NOT NULL REFERENCES courses(id),
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                needs_help BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP NOT NULL DEFAULT now()
            )
        """);

        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'student'
            )
        """);

        conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)");
        conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS teacher_reply TEXT");
        conn.execute("ALTER TABLE courses ADD COLUMN IF NOT EXISTS review_mode BOOLEAN NOT NULL DEFAULT FALSE")
        conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS approved BOOLEAN NOT NULL DEFAULT TRUE")

    
