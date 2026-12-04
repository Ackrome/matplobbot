# test_curriculum_session.py

`TestCurriculumSessionDates` exercises Session dates with real SQLAlchemy
statements in an isolated SQLite database and a stub RUZ client. It covers the
per-tick request cap, retry ordering, preservation of verified dates on a
failed refresh, term isolation, canonical evidence precedence, date-free result
states and strict matching of general credit rows. The migration smoke test
applies and reverses the Session snapshot revisions, including the zero version
for an existing row. Upgrade scenarios cover a bounded backlog of recently
checked groups, failure and retry with saved review selections, and the continued
availability of dated events in an archived semester.

From the repository root run `python -m unittest tests.test_curriculum_session`.
The suite uses the shared SQLAlchemy test adapter in `test_curriculum_service.py`
and the standard Alembic migration harness. It makes no network requests and
does not touch a real database. SQLite verifies statement behavior; validate
locking and release migration on PostgreSQL through the usual acceptance suite.
