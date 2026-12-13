# CoLearn Tasks

## Completed

- [x] Implement teacher-controlled, shared-control, and AI-delegation levels.
- [x] Provide a teacher dashboard with student activity, detail pages, and event history.
- [x] Decode the role from the JWT, protect teacher/student route trees, clear expired sessions, and add logout.
- [x] Add course rename and guarded deletion; preserve student history by refusing to delete courses with messages.
- [x] Show PDF indexing status and chunk count; replace a course's Neo4j chunks safely and retain the prior index when indexing fails.
- [x] Set up pytest and initial backend unit tests for policy, course management, and RAG indexing.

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

- [ ] Define a document indexing strategy covering PDF validation, structure-aware chunking, page/source metadata, and re-indexing/version behavior.
- [ ] Build a concept graph in Neo4j in addition to the existing vector index.
- [ ] Add exercises that can measure student progress without AI assistance.
