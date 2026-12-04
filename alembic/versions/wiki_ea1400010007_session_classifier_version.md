# Session snapshot classifier version

Alembic revision `ea1400010007` follows `ea1400010006`. Run
`alembic upgrade ea1400010007` to add `classifier_version` to
`curriculum_session_snapshots`. Existing rows and inserts from older clients
receive zero, identifying a snapshot with an unknown classifier. The migration
preserves lessons, verification timestamps and reviewed matches.

`upgrade()` and `downgrade()` use Alembic and SQLAlchemy. Downgrading to
`ea1400010006` drops the version column, so a later upgrade will queue active
legacy snapshots for verification again. Future changes to the classifier only
require raising the application version constant described in
[`curriculum_session.py`](../../shared_lib/services/wiki_curriculum_session.md).
