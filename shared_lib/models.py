# shared_lib/models.py
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class TeacherRatingCache(Base):
    """Public source aggregates keyed by university and normalized full name."""

    __tablename__ = "teacher_rating_cache"

    identity_key = Column(String(64), primary_key=True)
    university_key = Column(String(32), nullable=False)
    canonical_name = Column(String(255), nullable=False)
    status = Column(String(16), nullable=False, server_default="unavailable")
    profile = Column(JSON, nullable=True)
    provenance = Column(JSON, nullable=False, default=dict, server_default="{}")
    checked_at = Column(DateTime(timezone=True), nullable=True)
    next_check_at = Column(DateTime(timezone=True), nullable=False)
    last_attempt_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(String(48), nullable=True)
    refresh_token = Column(String(36), nullable=True)
    refresh_started_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("university_key", "canonical_name", name="uq_teacher_rating_identity"),
        CheckConstraint(
            "status IN ('matched', 'not_found', 'ambiguous', 'unavailable')",
            name="ck_teacher_rating_status",
        ),
    )


class CurriculumDocument(Base):
    """Reviewed official curriculum and a separately staged replacement PDF."""

    __tablename__ = "curriculum_documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    parent_document_id = Column(
        Integer,
        ForeignKey(
            "curriculum_documents.id",
            ondelete="SET NULL",
            name="fk_curriculum_documents_parent_document_id",
        ),
        nullable=True,
        index=True,
    )
    title = Column(String(500), nullable=False)
    source_url = Column(String(2048), nullable=False)
    program = Column(String(500), nullable=False)
    profile = Column(String(500), nullable=False)
    campus = Column(String(255), nullable=False)
    admission_year = Column(Integer, nullable=False)
    study_form = Column(String(100), nullable=False)
    scan_layout = Column(String(50), nullable=True)
    source_pdf = Column(LargeBinary, nullable=True)
    source_page_count = Column(Integer, nullable=True)
    pending_hash = Column(String(64), nullable=True)
    pending_assessments = Column(JSON, nullable=False, default=list)
    pending_warnings = Column(JSON, nullable=False, default=list)
    pending_status = Column(String(30), nullable=True)
    published_hash = Column(String(64), nullable=True)
    published_pdf = Column(LargeBinary, nullable=True)
    published_assessments = Column(JSON, nullable=False, default=list)
    published_at = Column(DateTime(timezone=True), nullable=True)
    checked_at = Column(DateTime(timezone=True), nullable=True)
    last_attempt_at = Column(DateTime(timezone=True), nullable=True)
    next_check_at = Column(DateTime(timezone=True), nullable=True, index=True)
    last_error = Column(String(80), nullable=True)
    refresh_token = Column(String(36), nullable=True)
    refresh_started_at = Column(DateTime(timezone=True), nullable=True)
    source_hash = Column(String(64), nullable=True)
    parsed_hash = Column(String(64), nullable=True)
    parser_version = Column(String(100), nullable=True)
    parse_method = Column(String(20), nullable=True)
    engine_version = Column(String(200), nullable=True)
    processing_state = Column(
        String(20), nullable=False, default="ready", server_default="ready", index=True
    )
    processing_token = Column(String(36), nullable=True)
    processing_started_at = Column(DateTime(timezone=True), nullable=True)
    processing_error = Column(String(80), nullable=True)


class CurriculumGroup(Base):
    """Explicit group identity and reviewed semester date ranges for one plan."""

    __tablename__ = "curriculum_groups"

    group_id = Column(String(128), primary_key=True)
    document_id = Column(
        Integer,
        ForeignKey("curriculum_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    group_name = Column(String(255), nullable=False)
    terms = Column(JSON, nullable=False, default=list)


class CurriculumSessionSnapshot(Base):
    """Last successful RUZ snapshot for one explicitly bound semester."""

    __tablename__ = "curriculum_session_snapshots"
    group_id = Column(
        String(128), ForeignKey("curriculum_groups.group_id", ondelete="CASCADE"), primary_key=True
    )
    semester = Column(Integer, primary_key=True)
    start_date = Column(Date, primary_key=True)
    end_date = Column(Date, primary_key=True)
    attempted_at = Column(DateTime(timezone=True), nullable=False)
    checked_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(String(32), nullable=True)
    classifier_version = Column(Integer, nullable=False, server_default="0")
    lessons = Column(JSON, nullable=False, default=list)
    date_resolutions = Column(JSON, nullable=False, default=dict, server_default="{}")


class User(Base):
    __tablename__ = "users"

    user_id = Column(BigInteger, primary_key=True)
    username = Column(String, nullable=True)
    full_name = Column(String, nullable=False)
    avatar_pic_url = Column(String, nullable=True)
    settings = Column(JSON, server_default="{}")
    onboarding_completed = Column(Boolean, server_default="false")
    calendar_secret = Column(String, unique=True, nullable=True)


class UserAction(Base):
    __tablename__ = "user_actions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    action_type = Column(String, nullable=False, index=True)
    action_details = Column(String, nullable=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    __table_args__ = (Index("ix_user_actions_user_id_timestamp", "user_id", "timestamp"),)


class UserFavorite(Base):
    __tablename__ = "user_favorites"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    code_path = Column(String, nullable=False)
    added_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("user_id", "code_path", name="uq_user_favorites_path"),)


class LatexCache(Base):
    __tablename__ = "latex_cache"

    formula_hash = Column(String, primary_key=True)
    image_url = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class UserGithubRepo(Base):
    __tablename__ = "user_github_repos"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    repo_path = Column(String, nullable=False)
    added_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("user_id", "repo_path", name="uq_user_repos_path"),)


class UserScheduleSubscription(Base):
    __tablename__ = "user_schedule_subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chat_id = Column(BigInteger, nullable=False)
    entity_type = Column(String, nullable=False)
    entity_id = Column(String, nullable=False)
    entity_name = Column(String, nullable=False)
    notification_time = Column(Time, nullable=False)
    is_active = Column(Boolean, server_default="true")
    last_schedule_hash = Column(String, nullable=True)
    deactivated_at = Column(DateTime(timezone=True), nullable=True)
    message_thread_id = Column(BigInteger, nullable=True)
    added_at = Column(DateTime(timezone=True), server_default=func.now())
    selected_modules = Column(JSON, server_default="[]", nullable=False)
    # Canonical profile fields shared by Telegram notifications and WebCal.
    profile_id = Column(String(128), nullable=True, index=True)
    timezone = Column(String(64), nullable=False, server_default="Europe/Moscow")
    delivery_mode = Column(String(16), nullable=False, server_default="telegram")
    lesson_mode = Column(String(16), nullable=False, server_default="all")
    calendar_enabled = Column(Boolean, nullable=False, server_default="true")

    __table_args__ = (
        UniqueConstraint(
            "chat_id", "entity_type", "entity_id", "notification_time", name="uq_schedule_subs"
        ),
        Index(
            "ix_user_subscriptions_notification_time_active",
            "notification_time",
            "is_active",
        ),
    )


class ScheduleNotificationSnapshot(Base):
    """Notification baseline; interactive cache refreshes never write this table."""

    __tablename__ = "schedule_notification_snapshots"

    entity_type = Column(String(32), primary_key=True)
    entity_id = Column(String, primary_key=True)
    schedule_data = Column(JSON, nullable=False)
    schedule_hash = Column(String(64), nullable=False)
    revision = Column(Integer, nullable=False, server_default="1")
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ScheduleHistoryEntry(Base):
    """One public lesson change from an atomically accepted source transition."""

    __tablename__ = "schedule_history_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_key = Column(String(64), nullable=False)
    position = Column(Integer, nullable=False)
    entity_type = Column(String(32), nullable=False)
    entity_id = Column(String, nullable=False)
    observed_at = Column(DateTime(timezone=True), nullable=False)
    kind = Column(String(16), nullable=False)
    before_lesson = Column(JSON, nullable=True)
    after_lesson = Column(JSON, nullable=True)
    fields = Column(JSON, nullable=False)

    __table_args__ = (
        UniqueConstraint("event_key", "position", name="uq_schedule_history_event_position"),
        Index("ix_schedule_history_entity_time", "entity_type", "entity_id", "observed_at"),
        Index("ix_schedule_history_time", "observed_at"),
    )


class ScheduleChangeDelivery(Base):
    """Durable Telegram outbox item for one schedule change and application user."""

    __tablename__ = "schedule_change_deliveries"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    event_key = Column(String(64), nullable=False)
    user_id = Column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    entity_type = Column(String(32), nullable=False)
    entity_id = Column(String, nullable=False)
    chat_id = Column(BigInteger, nullable=False)
    message_thread_id = Column(BigInteger, nullable=True)
    payload = Column(Text, nullable=False)
    delivery_kind = Column(String(16), nullable=False, server_default="change")
    expires_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(16), nullable=False, server_default="pending")
    attempt_count = Column(Integer, nullable=False, server_default="0")
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    locked_at = Column(DateTime(timezone=True), nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    failed_at = Column(DateTime(timezone=True), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "event_key",
            "user_id",
            name="uq_schedule_change_delivery_event_user",
        ),
        Index(
            "ix_schedule_change_deliveries_ready",
            "status",
            "next_attempt_at",
        ),
    )


class ChatSettings(Base):
    __tablename__ = "chat_settings"

    chat_id = Column(BigInteger, primary_key=True)
    settings = Column(JSON, server_default="{}")


class DisciplineShortName(Base):
    __tablename__ = "discipline_short_names"

    id = Column(Integer, primary_key=True, autoincrement=True)
    full_name = Column(String, nullable=False, unique=True)
    short_name = Column(String, nullable=False)
    approved_by = Column(BigInteger, ForeignKey("users.user_id", ondelete="SET NULL"))
    approved_at = Column(DateTime(timezone=True), server_default=func.now())


class UserDisabledShortName(Base):
    __tablename__ = "user_disabled_short_names"

    user_id = Column(BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)
    short_name_id = Column(
        Integer, ForeignKey("discipline_short_names.id", ondelete="CASCADE"), primary_key=True
    )


class CachedSchedule(Base):
    """Stores the raw schedule JSON for entities to avoid repeated API calls."""

    __tablename__ = "cached_schedules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_type = Column(String, nullable=False)
    entity_id = Column(String, nullable=False)
    entity_name = Column(String(255), nullable=True)
    schedule_data = Column(JSONB, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    covered_start = Column(Date, nullable=True)
    covered_end = Column(Date, nullable=True)

    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", name="uq_cached_schedule_entity"),
    )


class MailAccount(Base):
    """Encrypted mailbox connection owned by a Telegram user."""

    __tablename__ = "mail_accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "address", "host", name="uq_mail_owner_address_host"),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    address = Column(String(320), nullable=False)
    host = Column(String(253), nullable=False)
    protocol = Column(String(8), nullable=False)
    port = Column(Integer, nullable=False, default=993)
    credential = Column(LargeBinary, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    checkpoint = Column(LargeBinary, nullable=False)
    pending = Column(LargeBinary, nullable=True)
    status = Column(String(80), nullable=False, default="ready")


class SearchDocument(Base):
    __tablename__ = "search_documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_type = Column(String, nullable=False)
    source_path = Column(String, nullable=False)
    content = Column(String, nullable=False)
    metadata_ = Column("metadata", JSONB, nullable=True)
    content_ts = Column(TSVECTOR)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("source_type", "source_path", name="uq_search_doc_path"),)


class DisciplineModule(Base):
    __tablename__ = "discipline_modules"

    discipline_name = Column(String, primary_key=True)
    module_name = Column(String, nullable=False)


class WebAccount(Base):
    __tablename__ = "web_accounts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    role = Column(String, nullable=False, server_default="user")  # 'admin' или 'user'
    preferences = Column(JSON, server_default="{}", nullable=False)  # Настройки сайта

    # Для входа по логину/паролю
    username = Column(String, unique=True, nullable=True, index=True)
    password_hash = Column(String, nullable=True)
    auth_version = Column(Integer, nullable=False, default=0, server_default="0")

    # Для входа через Telegram
    telegram_id = Column(
        BigInteger, ForeignKey("users.user_id", ondelete="SET NULL"), unique=True, nullable=True
    )

    created_at = Column(DateTime(timezone=True), server_default=func.now())


class WebTokenRevocation(Base):
    """Persist revoked session identifiers until their signed expiration."""

    __tablename__ = "web_token_revocations"
    jti = Column(String(64), primary_key=True)
    account_id = Column(
        Integer, ForeignKey("web_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)


class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_id = Column(Integer, ForeignKey("web_accounts.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    project_type = Column(String, nullable=False, server_default="latex")
    build_cache = Column(LargeBinary, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ProjectFile(Base):
    __tablename__ = "project_files"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    file_path = Column(String, nullable=False)  # e.g. 'main.tex', 'images/logo.png'
    content_text = Column(String, nullable=True)  # Для кода
    content_binary = Column(LargeBinary, nullable=True)  # Для картинок
    is_main = Column(Boolean, server_default="false")

    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("project_id", "file_path", name="uq_project_file_path"),)


class ProjectVersion(Base):
    """Immutable named copy of one Studio project's compile inputs."""

    __tablename__ = "project_versions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(120), nullable=False)
    project_name = Column(String, nullable=False)
    project_type = Column(String, nullable=False)
    file_count = Column(Integer, nullable=False)
    byte_count = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_project_version_name"),)


class ProjectVersionFile(Base):
    __tablename__ = "project_version_files"
    version_id = Column(
        Integer, ForeignKey("project_versions.id", ondelete="CASCADE"), primary_key=True
    )
    file_path = Column(String, primary_key=True)
    content_text = Column(String, nullable=True)
    content_binary = Column(LargeBinary, nullable=True)
    is_main = Column(Boolean, nullable=True)


class ProductEvent(Base):
    """Small, content-free outcome events; account deletion cascades to these rows."""

    __tablename__ = "product_events"
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    duration_ms = Column(Integer, nullable=True)
    event_name = Column(String(48), nullable=False)
    web_account_id = Column(Integer, ForeignKey("web_accounts.id", ondelete="CASCADE"))
    telegram_user_id = Column(BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"))
    dedupe_key = Column(String(160), unique=True, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        CheckConstraint(
            "duration_ms IS NULL OR (duration_ms >= 0 AND duration_ms <= 3600000)",
            name="ck_product_event_duration",
        ),
        CheckConstraint(
            "(web_account_id IS NULL) <> (telegram_user_id IS NULL)",
            name="ck_product_event_one_actor",
        ),
        Index("ix_product_events_created_event", "created_at", "event_name"),
        Index("ix_product_events_web_account", "web_account_id"),
        Index("ix_product_events_telegram_user", "telegram_user_id"),
    )
