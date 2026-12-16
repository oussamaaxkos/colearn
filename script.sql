-- CoLearn organization schema
-- Run in Neon SQL Editor. This script is additive and preserves existing courses,
-- messages, and events. It places current data into a temporary Legacy hierarchy.
-- module_id stays nullable for compatibility with the current API; new application
-- code will pass module_id explicitly and can make it NOT NULL in a later migration.

BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.users WHERE role = 'teacher') THEN
        RAISE EXCEPTION 'Create at least one teacher account before running script.sql';
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.majors (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL CHECK (btrim(name) <> ''),
    owner_teacher_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (owner_teacher_id, name),
    UNIQUE (id, owner_teacher_id)
);

CREATE TABLE IF NOT EXISTS public.modules (
    id SERIAL PRIMARY KEY,
    major_id INTEGER NOT NULL REFERENCES public.majors(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (btrim(name) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (major_id, name),
    UNIQUE (id, major_id)
);

CREATE TABLE IF NOT EXISTS public.sections (
    id SERIAL PRIMARY KEY,
    module_id INTEGER NOT NULL,
    major_id INTEGER NOT NULL,
    name TEXT NOT NULL CHECK (btrim(name) <> ''),
    join_code_hash TEXT UNIQUE,
    join_code_expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (module_id, major_id)
        REFERENCES public.modules(id, major_id) ON DELETE CASCADE,
    UNIQUE (module_id, name),
    UNIQUE (id, major_id)
);

CREATE TABLE IF NOT EXISTS public.major_students (
    student_id INTEGER PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    major_id INTEGER NOT NULL REFERENCES public.majors(id) ON DELETE CASCADE,
    assigned_by INTEGER REFERENCES public.users(id) ON DELETE SET NULL,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (student_id, major_id)
);

CREATE TABLE IF NOT EXISTS public.section_teachers (
    section_id INTEGER NOT NULL REFERENCES public.sections(id) ON DELETE CASCADE,
    teacher_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    assigned_by INTEGER REFERENCES public.users(id) ON DELETE SET NULL,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (section_id, teacher_id)
);

CREATE TABLE IF NOT EXISTS public.section_students (
    student_id INTEGER NOT NULL,
    major_id INTEGER NOT NULL,
    section_id INTEGER NOT NULL,
    enrolled_by INTEGER REFERENCES public.users(id) ON DELETE SET NULL,
    enrolled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, section_id),
    FOREIGN KEY (student_id, major_id)
        REFERENCES public.major_students(student_id, major_id) ON DELETE CASCADE,
    FOREIGN KEY (section_id, major_id)
        REFERENCES public.sections(id, major_id) ON DELETE CASCADE
);

ALTER TABLE public.courses
    ADD COLUMN IF NOT EXISTS module_id INTEGER;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'courses_module_id_fkey'
          AND conrelid = 'public.courses'::regclass
    ) THEN
        ALTER TABLE public.courses
            ADD CONSTRAINT courses_module_id_fkey
            FOREIGN KEY (module_id)
            REFERENCES public.modules(id)
            ON DELETE RESTRICT;
    END IF;
END
$$;

-- Use the first existing teacher as the owner of the migration container.
INSERT INTO public.majors (name, owner_teacher_id)
SELECT 'Legacy Major', teacher.id
FROM (
    SELECT id
    FROM public.users
    WHERE role = 'teacher'
    ORDER BY id
    LIMIT 1
) AS teacher
ON CONFLICT (owner_teacher_id, name) DO NOTHING;

INSERT INTO public.modules (major_id, name)
SELECT major.id, 'Legacy Module'
FROM public.majors AS major
WHERE major.name = 'Legacy Major'
  AND major.owner_teacher_id = (
      SELECT MIN(id) FROM public.users WHERE role = 'teacher'
  )
ON CONFLICT (major_id, name) DO NOTHING;

INSERT INTO public.sections (module_id, major_id, name)
SELECT module.id, module.major_id, 'Legacy Section'
FROM public.modules AS module
JOIN public.majors AS major ON major.id = module.major_id
WHERE module.name = 'Legacy Module'
  AND major.name = 'Legacy Major'
  AND major.owner_teacher_id = (
      SELECT MIN(id) FROM public.users WHERE role = 'teacher'
  )
ON CONFLICT (module_id, name) DO NOTHING;

-- Assign every existing teacher to the legacy section so existing access is preserved.
INSERT INTO public.section_teachers (section_id, teacher_id, assigned_by)
SELECT section.id, teacher.id, major.owner_teacher_id
FROM public.sections AS section
JOIN public.modules AS module ON module.id = section.module_id
JOIN public.majors AS major ON major.id = module.major_id
CROSS JOIN public.users AS teacher
WHERE section.name = 'Legacy Section'
  AND module.name = 'Legacy Module'
  AND major.name = 'Legacy Major'
  AND major.owner_teacher_id = (
      SELECT MIN(id) FROM public.users WHERE role = 'teacher'
  )
  AND teacher.role = 'teacher'
ON CONFLICT (section_id, teacher_id) DO NOTHING;

-- Keep each student in one major, while allowing multiple sections within it.
INSERT INTO public.major_students (student_id, major_id, assigned_by)
SELECT student.id, major.id, major.owner_teacher_id
FROM public.users AS student
CROSS JOIN public.majors AS major
WHERE student.role = 'student'
  AND major.name = 'Legacy Major'
  AND major.owner_teacher_id = (
      SELECT MIN(id) FROM public.users WHERE role = 'teacher'
  )
ON CONFLICT (student_id) DO NOTHING;

INSERT INTO public.section_students (student_id, major_id, section_id, enrolled_by)
SELECT membership.student_id, section.major_id, section.id, major.owner_teacher_id
FROM public.major_students AS membership
JOIN public.sections AS section ON section.major_id = membership.major_id
JOIN public.modules AS module ON module.id = section.module_id
JOIN public.majors AS major ON major.id = section.major_id
JOIN public.users AS student ON student.id = membership.student_id
WHERE student.role = 'student'
  AND section.name = 'Legacy Section'
  AND module.name = 'Legacy Module'
  AND major.name = 'Legacy Major'
  AND major.owner_teacher_id = (
      SELECT MIN(id) FROM public.users WHERE role = 'teacher'
  )
ON CONFLICT (student_id, section_id) DO NOTHING;

-- Preserve the existing application during the transition: unassigned courses
-- and courses created by the old API go to the legacy module.
UPDATE public.courses
SET module_id = module.id
FROM public.modules AS module
JOIN public.majors AS major ON major.id = module.major_id
WHERE public.courses.module_id IS NULL
  AND module.name = 'Legacy Module'
  AND major.name = 'Legacy Major'
  AND major.owner_teacher_id = (
      SELECT MIN(id) FROM public.users WHERE role = 'teacher'
  );

DO $$
DECLARE
    legacy_module_id INTEGER;
BEGIN
    SELECT module.id
    INTO legacy_module_id
    FROM public.modules AS module
    JOIN public.majors AS major ON major.id = module.major_id
    WHERE module.name = 'Legacy Module'
      AND major.name = 'Legacy Major'
      AND major.owner_teacher_id = (
          SELECT MIN(id) FROM public.users WHERE role = 'teacher'
      )
    LIMIT 1;

    IF legacy_module_id IS NULL THEN
        RAISE EXCEPTION 'Could not create or find the Legacy Module';
    END IF;

    EXECUTE format(
        'ALTER TABLE public.courses ALTER COLUMN module_id SET DEFAULT %s',
        legacy_module_id
    );
END
$$;

CREATE INDEX IF NOT EXISTS idx_modules_major_id
    ON public.modules (major_id);
CREATE INDEX IF NOT EXISTS idx_sections_module_id
    ON public.sections (module_id);
CREATE INDEX IF NOT EXISTS idx_section_teachers_teacher_id
    ON public.section_teachers (teacher_id);
CREATE INDEX IF NOT EXISTS idx_major_students_major_id
    ON public.major_students (major_id);
CREATE INDEX IF NOT EXISTS idx_section_students_student_id
    ON public.section_students (student_id);
CREATE INDEX IF NOT EXISTS idx_courses_module_id
    ON public.courses (module_id);
CREATE INDEX IF NOT EXISTS idx_messages_course_user
    ON public.messages (course_id, user_id);

COMMIT;

-- Student conversation history; older messages are grouped by student and course.
BEGIN;

CREATE TABLE IF NOT EXISTS public.conversations (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    course_id INTEGER REFERENCES public.courses(id),
    title TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE public.messages
    ADD COLUMN IF NOT EXISTS conversation_id INTEGER
    REFERENCES public.conversations(id);
ALTER TABLE public.messages
    ADD COLUMN IF NOT EXISTS sources JSONB NOT NULL DEFAULT '[]'::jsonb;

WITH legacy_conversations AS (
    SELECT user_id, course_id, MIN(id) AS first_message_id,
           MIN(created_at) AS created_at, MAX(created_at) AS updated_at
    FROM public.messages
    WHERE conversation_id IS NULL AND user_id IS NOT NULL
    GROUP BY user_id, course_id
),
created_conversations AS (
    INSERT INTO public.conversations (user_id, course_id, title, created_at, updated_at)
    SELECT legacy.user_id, legacy.course_id,
           LEFT(first_message.question, 80),
           legacy.created_at, legacy.updated_at
    FROM legacy_conversations legacy
    JOIN public.messages first_message ON first_message.id = legacy.first_message_id
    RETURNING id, user_id, course_id
)
UPDATE public.messages message
SET conversation_id = conversation.id
FROM created_conversations conversation
WHERE message.conversation_id IS NULL
  AND message.user_id = conversation.user_id
  AND message.course_id = conversation.course_id;

CREATE INDEX IF NOT EXISTS idx_messages_conversation_created
    ON public.messages (conversation_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_conversations_user_updated
    ON public.conversations (user_id, updated_at DESC);

COMMIT;

-- First-login email verification and administrator-provisioned accounts.
BEGIN;

ALTER TABLE public.users
    ADD COLUMN IF NOT EXISTS personal_email TEXT,
    ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS email_otp_challenge_hash TEXT,
    ADD COLUMN IF NOT EXISTS email_otp_hash TEXT,
    ADD COLUMN IF NOT EXISTS email_otp_expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS email_otp_attempts INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS email_otp_last_sent_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_users_email_otp_challenge
    ON public.users (email_otp_challenge_hash)
    WHERE email_otp_challenge_hash IS NOT NULL;

COMMIT;
