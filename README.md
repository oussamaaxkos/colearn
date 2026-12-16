# CoLearn Tasks

## Completed

- [x] Implement teacher-controlled, shared-control, and AI-delegation levels.
- [x] Provide a teacher dashboard with student activity, detail pages, and event history.
- [x] Decode the role from the JWT, protect teacher/student route trees, clear expired sessions, and add logout.
- [x] Add course rename and guarded deletion; preserve student history by refusing to delete courses with messages.
- [x] Show PDF indexing status and indexed-block count; replace a course's Neo4j document tree safely and retain the prior index when indexing fails.
- [x] Set up pytest and initial backend unit tests for policy, course management, and RAG indexing.
- [x] Add the major → module → section database structure and place existing records in the Legacy hierarchy without deleting course or message history.
- [x] Add teacher APIs to manage majors, modules, sections, instructors, and student rosters; students can enroll by expiring class code or teacher email assignment.
- [x] Enforce one-major-per-student and restrict course, message, teacher-reply, event, and dashboard data to the student's enrolled sections and teachers assigned to those sections.
- [x] Add teacher hierarchy and roster controls plus student class-code enrollment; prevent moving courses that already have student messages.
- [x] Test one-major enrollment, same-major multi-section enrollment, invalid/expired codes, and teacher access denial for unassigned courses/messages.
- [x] Disable public registration and let administrators provision teacher and student accounts with temporary passwords and personal-email verification.
- [x] Assign provisioned students to a major and let teachers bulk-enroll that major's students into a section while retaining individual assignment.
- [x] Let administrators change an existing student's major, remove old-major section enrollments, and retain message/event records.
- [x] Require first-login email verification and a password change before provisioned users can access their role-protected pages.
- [x] Add administration account-provisioning screens and backend tests for provisioning and first-login authentication.
- [x] Store original course PDFs in private local MinIO, serve them only to enrolled students and assigned teachers, and clean replaced/deleted files.
- [x] Build the local MinIO development image from upstream source because the prebuilt community image is no longer published.
- [x] Add a split student PDF reader and conversation panel with selectable passages for AI help or direct teacher help requests.
- [x] Use course-scoped recent conversation context for AI follow-ups and semantic retrieval, while keeping new standalone questions independent of old topics.
- [x] Let the AI suggest teacher help after repeated confusion or human judgment needs; students must approve or decline before a help request is sent.
- [x] Add a student mode that shortlists joined-section PDFs with BM25, auto-selects a unique explicit course-name match, otherwise uses LLM reranking and student confirmation when confidence is low.
- [x] Add separate student conversation threads with selectable history, cross-course messages, per-message source labels, and one-time migration of older course conversations.
- [x] Parse uploaded course PDFs through MinerU, preserve the page/section/block tree and original metadata in Neo4j, and store returned images alongside the PDF in MinIO.

## Remaining

### Course and student workflows

- [ ] Add course search and filtering for teachers and students.
- [ ] Improve the student dashboard with progress, answered/pending status, and clearer help-request tracking.
- [ ] Complete hint review: show why a hint was held, add a reject action, and distinguish AI hints from teacher edits and replies.

### Student memory and teacher follow-up

- [ ] Design a student learning profile with a clear, teacher-defined proficiency level and evidence-based facts such as strengths, goals, and areas needing support.
- [ ] Define consent, privacy, retention, and teacher correction/deletion rules for stored student memories.
- [ ] Show the student's level, learning profile, question history, help requests, and progress together in the teacher dashboard.
- [ ] Let the LLM use relevant, teacher-approved student profile facts when generating hints; avoid inventing or exposing unrelated personal information.
- [ ] Define and implement a teacher follow-up workflow for students, such as notes, reminders, and next steps.

### Teacher analytics

- [ ] Show question counts by course and by day.
- [ ] Calculate and display average teacher response time.
- [ ] Identify frequently asked topics.
- [ ] Show most-used AI hints and open help requests.

### Reliability and testing

- [ ] Complete consistent loading, retry, empty, and error states across student and teacher screens.
- [ ] Validate PDF type, size, and readability before indexing, and provide actionable upload errors.
- [ ] Handle Neo4j and Groq outages with clear status, safe retries, and preserved user work.
- [ ] Expand backend endpoint/integration tests and add frontend tests.

### Document strategy and future learning tools

- [ ] Define a document indexing strategy covering PDF validation, structure-aware blocks, page/source metadata, and re-indexing/version behavior.
- [ ] Build a concept graph in Neo4j in addition to the existing vector index.
- [ ] Add exercises that can measure student progress without AI assistance.

### Setup and rollout

- Set `MINERU_API` in the project-root `.env` before starting Docker Compose; MinerU parsing requires an API token. `MINERU_LANGUAGE` is optional and defaults to `en`.
- [ ] Re-upload courses indexed before MinIO was added; those original PDF files were not retained.
- [ ] Apply the account activation and email-verification migration in `script.sql`.
- [ ] Set `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and working SMTP settings in `backend/.env` before provisioning or activating accounts.
