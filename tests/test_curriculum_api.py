"""Curriculum API authorization, upload bounds, source validation and public caching contract."""

import asyncio
import os
import unittest
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "curriculum-api-test-secret-at-least-32-bytes")

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from fastapi_stats_app.auth import get_current_user
from fastapi_stats_app.routers import curriculum_router as api
from shared_lib.models import CurriculumDocument, CurriculumGroup, CurriculumSessionSnapshot
from shared_lib.services import curriculum_session
from tests.test_curriculum_documents import HEADERS, synthetic_pdf
from tests.test_curriculum_service import _AsyncSession


class TestCurriculumAPI(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(api.router, prefix="/api")
        self.app.dependency_overrides[get_current_user] = lambda: {"role": "admin", "id": 1}
        self.app.dependency_overrides[api.get_shared_http_session] = lambda: object()
        self.rate_limit = patch.object(api, "enforce_rate_limit", AsyncMock())
        self.rate = self.rate_limit.start()
        self.addCleanup(self.rate_limit.stop)
        self.module_map = AsyncMock(return_value={})
        self.module_cache = AsyncMock(return_value=None)
        for name, mock in (
            ("get_discipline_modules_map", self.module_map),
            ("get_cached_schedule", self.module_cache),
        ):
            dependency = patch.object(api.service, name, mock)
            dependency.start()
            self.addCleanup(dependency.stop)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.metadata = {
            "title": "Plan 2023",
            "source_url": "https://www.fa.ru/upload/plan.pdf",
            "program": "01.03.02",
            "profile": "Applied ML",
            "campus": "Moscow",
            "admission_year": 2023,
            "study_form": "Full time",
        }

    def test_every_admin_endpoint_rejects_non_admin_without_work(self):
        self.app.dependency_overrides[get_current_user] = lambda: {"role": "user", "id": 2}
        routes = [
            ("get", "/curricula"),
            ("get", "/curricula/session-coverage"),
            ("get", "/curricula/session-reviews?group_id=164377&semester=5"),
            ("put", "/curricula/session-reviews"),
            ("post", "/curricula"),
            ("get", "/curricula/1"),
            ("post", "/curricula/1/refresh"),
            ("put", "/curricula/1/document"),
            ("get", "/curricula/1/document"),
            ("post", "/curricula/1/publish"),
            ("post", "/curricula/1/extend"),
            ("put", "/curricula/1/groups"),
            ("delete", "/curricula/1"),
            ("post", "/curricula/1/reprocess"),
            ("put", "/curricula/1/scan-layout"),
        ]
        for method, path in routes:
            with self.subTest(path=path, method=method):
                response = getattr(self.client, method)("/api" + path)
                self.assertEqual(response.status_code, 403)

    def test_session_coverage_returns_admin_only_no_store_snapshot(self):
        payload = {"groups": [{"group_id": "164377", "terms": []}]}
        with patch.object(api, "admin_session_coverage", AsyncMock(return_value=payload)) as query:
            response = self.client.get("/api/curricula/session-coverage")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json(), payload)
        query.assert_awaited_once_with()

    def test_session_disciplines_use_timetable_modules_and_manual_mappings(self):
        names = ("Core mathematics", "Applied ML", "Robotics", "Data science")
        plan = {
            "status": "confirmed",
            "group_id": "123",
            "term": {"semester": 7, "start_date": "2026-09-01", "end_date": "2027-01-31"},
            "assessments": [{"discipline_name": name, "source_sha256": "a" * 64} for name in names],
        }
        self.module_map.return_value = {"Applied ML": "Module A", "Data science": "Module C"}
        self.module_cache.return_value = [
            {"date": "2026-10-12", "discipline": "Applied ML", "group": '123 Модуль "Wrong"'},
            {"date": "2026-10-12", "discipline": "Robotics", "group": '123 Модуль "Module B"'},
            {
                "date": "2027-02-12",
                "discipline": "Core mathematics",
                "group": '123 Модуль "Wrong term"',
            },
            {
                "date": "2026-10-12",
                "discipline": "Core mathematics",
                "group": '123 Модуль "Deleted"',
                "deletion_mark": True,
            },
        ]
        with patch.object(api.service, "lookup_curriculum_session", AsyncMock(return_value=plan)):
            response = self.client.get(
                "/api/schedule/session", params={"group_id": "123", "semester": 7}
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            {row["discipline_name"]: row["modules"] for row in response.json()["assessments"]},
            dict(zip(names, ([], ["Module A"], ["Module B"], ["Module C"]), strict=True)),
        )
        self.module_cache.assert_awaited_once_with("group", "123")

    def test_review_confirms_only_the_exact_group_term_and_candidates(self):
        path = "/api/curricula/session-reviews"
        term = {"semester": 5, "start_date": "2026-09-01", "end_date": "2027-01-22"}
        payload = {
            "group_id": "164377",
            "term": term,
            "event_key": "a" * 64,
            "review_key": "b" * 64,
            "candidate_key": "c" * 64,
            "expected_selected": None,
        }
        with (
            patch.object(
                api, "admin_session_reviews", AsyncMock(return_value={"reviews": []})
            ) as list_reviews,
            patch.object(api, "confirm_session_review", AsyncMock()) as confirm,
        ):
            listed = self.client.get(path, params={"group_id": "164377", "semester": 5})
            self.assertEqual(listed.headers["cache-control"], "no-store")
            list_reviews.assert_awaited_once_with("164377", 5)
            result = self.client.put(path, json=payload)
            self.assertEqual(result.status_code, 204)
            self.assertEqual(result.headers["cache-control"], "no-store")
            confirm.assert_awaited_once_with(**payload)
            invalid = self.client.put(path, json={**payload, "event_key": "made up"})
            self.assertEqual(invalid.status_code, 422)

    def test_official_source_validation_blocks_unrelated_and_internal_urls(self):
        with patch.object(
            api.service, "create_curriculum", AsyncMock(return_value={"id": 1})
        ) as create:
            good = self.client.post("/api/curricula", json=self.metadata)
            self.assertEqual(good.status_code, 201)
            for url in (
                "http://www.fa.ru/a.pdf",
                "https://fa.ru.evil.test/a.pdf",
                "https://127.0.0.1/a.pdf",
                "file:///a.pdf",
            ):
                response = self.client.post(
                    "/api/curricula", json={**self.metadata, "source_url": url}
                )
                self.assertEqual(response.status_code, 422, url)
            self.assertEqual(create.await_count, 1)

    def test_explicit_scan_layout_schema_and_reset(self):
        with patch.object(
            api.service, "create_curriculum", AsyncMock(return_value={"id": 1})
        ) as create:
            response = self.client.post(
                "/api/curricula", json={**self.metadata, "scan_layout": "fa_legacy_v1"}
            )
            self.assertEqual(response.status_code, 201)
            self.assertEqual(create.await_args.args[0]["scan_layout"], "fa_legacy_v1")
            self.assertEqual(
                self.client.post(
                    "/api/curricula", json={**self.metadata, "scan_layout": "guess"}
                ).status_code,
                422,
            )
        with patch.object(
            api.service, "set_scan_layout", AsyncMock(return_value={"scan_layout": None})
        ) as change:
            for value in ("fa_legacy_v1", "fa_compact_v1", None):
                response = self.client.put(
                    "/api/curricula/1/scan-layout", json={"scan_layout": value}
                )
                self.assertEqual(response.status_code, 200)
                change.assert_awaited_with(1, value)
            for body in ({}, {"scan_layout": "guess"}, {"scan_layout": None, "extra": True}):
                self.assertEqual(
                    self.client.put("/api/curricula/1/scan-layout", json=body).status_code, 422
                )
            self.assertEqual(change.await_count, 3)

    def test_supplement_parent_id_is_optional_strict_and_positive(self):
        with patch.object(
            api.service,
            "create_curriculum",
            AsyncMock(return_value={"id": 2, "parent_document_id": 1}),
        ) as create:
            response = self.client.post(
                "/api/curricula", json={**self.metadata, "parent_document_id": 1}
            )
            self.assertEqual(response.status_code, 201)
            self.assertEqual(create.await_args.args[0]["parent_document_id"], 1)
            for invalid in (0, -1, True, "1", 1.5):
                with self.subTest(parent=invalid):
                    self.assertEqual(
                        self.client.post(
                            "/api/curricula", json={**self.metadata, "parent_document_id": invalid}
                        ).status_code,
                        422,
                    )
            self.assertEqual(create.await_count, 1)

    def test_supplement_http_scope_provenance_binding_and_deletion(self):
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        self.addCleanup(engine.dispose)
        CurriculumDocument.__table__.create(engine)
        CurriculumGroup.__table__.create(engine)

        @asynccontextmanager
        async def sessions():
            with Session(engine, expire_on_commit=False) as db:
                yield _AsyncSession(db)

        base_row = {
            "discipline_code": "base.1",
            "discipline_name": "Base course",
            "semester": 7,
            "kind": "exam",
            "page": 1,
            "evidence": "Exam in semester 7",
        }
        child_row = {
            "discipline_code": "brs.1",
            "discipline_name": "Graph learning",
            "semester": 7,
            "kind": "pass",
            "page": 35,
            "evidence": "Pass in semester 7",
        }
        with patch.object(api.service, "get_session", sessions):
            parent = self.client.post("/api/curricula", json=self.metadata).json()
            child_meta = {
                **self.metadata,
                "parent_document_id": parent["id"],
                "title": "BRS",
                "source_url": "https://www.fa.ru/upload/brs.pdf",
            }
            self.assertEqual(
                self.client.post(
                    "/api/curricula", json={**child_meta, "admission_year": 2025}
                ).status_code,
                422,
            )
            self.assertEqual(
                self.client.post(
                    "/api/curricula", json={**child_meta, "parent_document_id": 999}
                ).status_code,
                404,
            )
            response = self.client.post("/api/curricula", json=child_meta)
            self.assertEqual(response.status_code, 201, response.text)
            child = response.json()
            self.assertEqual(child["parent_document_id"], parent["id"])
            self.assertEqual(
                self.client.post(
                    "/api/curricula", json={**child_meta, "parent_document_id": child["id"]}
                ).status_code,
                422,
            )
            self.assertEqual(
                self.client.put(
                    f"/api/curricula/{child['id']}/groups", json={"groups": []}
                ).status_code,
                422,
            )
            for document, row, pages, pdf in (
                (parent, base_row, 2, b"%PDF-base"),
                (child, child_row, 40, b"%PDF-brs"),
            ):
                prefix = f"/api/curricula/{document['id']}"
                self.assertEqual(
                    self.client.put(
                        prefix + "/document",
                        content=pdf,
                        headers={"Content-Type": "application/pdf"},
                    ).status_code,
                    200,
                )
                with patch.object(
                    api.service,
                    "parse_document_in_worker",
                    AsyncMock(
                        return_value={
                            "status": "needs_review",
                            "assessments": [row],
                            "warnings": [],
                            "page_count": pages,
                        }
                    ),
                ):
                    asyncio.run(api.service.process_curriculum_queue())
                candidate = self.client.get(prefix).json()
                self.assertEqual(
                    self.client.post(
                        prefix + "/publish",
                        json={"expected_hash": candidate["pending_hash"], "assessments": [row]},
                    ).status_code,
                    200,
                )
            mapping = {
                "groups": [
                    {
                        "group_id": "group",
                        "group_name": "Group",
                        "terms": [
                            {"semester": 7, "start_date": "2026-09-01", "end_date": "2027-01-31"},
                        ],
                    }
                ]
            }
            self.assertEqual(
                self.client.put(f"/api/curricula/{parent['id']}/groups", json=mapping).status_code,
                200,
            )
            result = self.client.get(
                "/api/schedule/curriculum",
                params={
                    "group_id": "group",
                    "discipline": "Graph learning",
                    "lesson_date": "2026-10-09",
                },
            ).json()
            self.assertEqual(result["status"], "confirmed")
            row = result["assessments"][0]
            self.assertEqual(
                (row["page"], row["source_url"], row["source_title"]),
                (35, child_meta["source_url"], "BRS"),
            )
            self.assertEqual(self.client.get(row["snapshot_url"]).content, b"%PDF-brs")
            registry = self.client.get("/api/curricula").json()
            self.assertEqual(
                next(d for d in registry if d["id"] == child["id"])["parent_document_id"],
                parent["id"],
            )
            self.assertEqual(self.client.delete(f"/api/curricula/{parent['id']}").status_code, 204)
            self.assertIsNone(
                self.client.get(f"/api/curricula/{child['id']}").json()["parent_document_id"]
            )
            self.assertEqual(self.client.get(row["snapshot_url"]).content, b"%PDF-brs")

    def test_real_pdf_import_review_mapping_and_snapshot_through_http(self):
        """Exercise API schemas, actual PDF parser and SQL persistence together."""
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        self.addCleanup(engine.dispose)
        CurriculumDocument.__table__.create(engine)
        CurriculumGroup.__table__.create(engine)

        @asynccontextmanager
        async def sessions():
            with Session(engine, expire_on_commit=False) as db:
                yield _AsyncSession(db)

        original = synthetic_pdf([HEADERS, ["B1.01", "Machine learning", "7", "", "", "7", ""]])
        replacement = synthetic_pdf([HEADERS, ["B1.01", "Machine learning", "", "7", "", "", ""]])
        with patch.object(api.service, "get_session", sessions):
            created = self.client.post("/api/curricula", json=self.metadata)
            self.assertEqual(created.status_code, 201, created.text)
            prefix = f"/api/curricula/{created.json()['id']}"
            imported = self.client.put(
                prefix + "/document", content=original, headers={"Content-Type": "application/pdf"}
            )
            self.assertEqual(imported.status_code, 200, imported.text)
            self.assertEqual(imported.json()["processing_state"], "queued")
            # The HTTP request only persisted a job. Exercise the actual bounded
            # child process separately, like the scheduler's minute tick.
            completed = asyncio.run(api.service.process_curriculum_queue())
            self.assertEqual(completed, {"processed": 1, "failed": 0})
            candidate = self.client.get(prefix).json()
            self.assertEqual(candidate["status"], "parsed")
            self.assertEqual(len(candidate["candidates"]), 2)
            published = self.client.post(
                prefix + "/publish",
                json={
                    "expected_hash": candidate["pending_hash"],
                    "assessments": candidate["candidates"],
                },
            )
            self.assertEqual(published.status_code, 200, published.text)
            self.assertEqual(published.json()["status"], "published")
            bound = self.client.put(
                prefix + "/groups",
                json={
                    "groups": [
                        {
                            "group_id": "test-group",
                            "group_name": "Test group",
                            "terms": [
                                {
                                    "semester": 7,
                                    "start_date": "2026-09-01",
                                    "end_date": "2027-01-31",
                                }
                            ],
                        }
                    ]
                },
            )
            self.assertEqual(bound.status_code, 200, bound.text)
            query = {
                "group_id": "test-group",
                "discipline": "Machine learning",
                "lesson_date": "2026-10-09",
            }
            lookup = self.client.get("/api/schedule/curriculum", params=query).json()
            self.assertEqual(lookup["status"], "confirmed")
            self.assertEqual({row["kind"] for row in lookup["assessments"]}, {"exam", "coursework"})
            snapshot = lookup["assessments"][0]["snapshot_url"]
            self.assertEqual(self.client.get(snapshot).content, original)
            session_query = {"group_id": "test-group", "reference_date": "2026-10-09"}
            with patch.object(api, "cached_session_dates", AsyncMock()) as fetch:
                planned = self.client.get("/api/schedule/session", params=session_query).json()
                fetch.assert_not_awaited()
            self.assertEqual(planned["term"]["semester"], 7)
            self.assertEqual(planned["dates_status"], "unchecked")
            self.assertEqual(
                {row["kind"] for row in planned["assessments"]}, {"exam", "coursework"}
            )
            assessment = {
                "discipline": "Machine learning",
                "date": "2027-01-18",
                "beginLesson": "10:10",
                "kindOfWork": "Экзамен",
                "auditorium": "303",
                "lessonOid": 987,
            }
            curriculum_rows = [
                assessment,
                {**assessment, "kindOfWork": "Консультация перед экзаменом", "date": "2027-01-17"},
                {**assessment, "discipline": "Machine learnin", "date": "2027-01-19"},
            ]
            checked = datetime.now(UTC)
            lookup = AsyncMock(
                return_value=(curriculum_rows, checked, ("2026-09-01", "2027-01-31"))
            )
            CurriculumSessionSnapshot.__table__.create(engine)
            with (
                patch.object(curriculum_session, "get_session", sessions),
                patch.object(curriculum_session, "get_cached_schedule_with_coverage", lookup),
                patch.object(curriculum_session, "create_ruz_api_client") as ruz,
            ):
                dated = self.client.get(
                    "/api/schedule/session", params={**session_query, "include_dates": True}
                ).json()
                self.assertEqual(dated["dates_status"], "checked")
                self.assertEqual(dated["dates_checked_at"], checked.isoformat())
                self.assertEqual(
                    [(row["date"], row["room"], row["lesson_id"]) for row in dated["events"]],
                    [("2027-01-18", "303", "987")],
                )
                lookup.return_value = (curriculum_rows, checked, ("2027-01-17", "2027-01-24"))
                partial = self.client.get(
                    "/api/schedule/session", params={**session_query, "include_dates": True}
                ).json()
                self.assertEqual(partial["dates_status"], "partial")
                self.assertEqual(partial["assessments"], planned["assessments"])
                self.assertEqual(partial["events"], dated["events"])
                ruz.assert_not_called()
            spring_query = {
                **query,
                "lesson_date": "2027-02-02",
                "discipline": "Reviewed practice",
            }
            extension = {
                "expected_hash": published.json()["published_hash"],
                "assessments": [
                    {
                        "discipline_code": "B.2.1.1",
                        "discipline_name": "Reviewed practice",
                        "semester": 8,
                        "kind": "graded_pass",
                        "page": 1,
                        "evidence": "Control cell reviewed",
                    }
                ],
                "groups": [
                    {
                        "group_id": "test-group",
                        "group_name": "Test group",
                        "terms": [
                            {"semester": 8, "start_date": "2027-02-02", "end_date": "2027-07-05"}
                        ],
                    }
                ],
            }
            self.assertEqual(
                self.client.get("/api/schedule/curriculum", params=spring_query).json()["reason"],
                "semester_unmapped",
            )
            extended = self.client.post(prefix + "/extend", json=extension)
            self.assertEqual(extended.status_code, 200, extended.text)
            spring = self.client.get("/api/schedule/curriculum", params=spring_query).json()
            self.assertEqual((spring["status"], spring["semester"]), ("confirmed", 8))
            self.assertEqual(spring["assessments"][0]["kind"], "graded_pass")
            self.assertEqual(spring["assessments"][0]["snapshot_url"], snapshot)
            updated = self.client.put(
                prefix + "/document",
                content=replacement,
                headers={"Content-Type": "application/pdf"},
            )
            self.assertEqual(updated.status_code, 200)
            lookup = self.client.get("/api/schedule/curriculum", params=query).json()
            self.assertTrue(lookup["stale"])
            self.assertEqual({row["kind"] for row in lookup["assessments"]}, {"exam", "coursework"})
            self.assertEqual(self.client.get(snapshot).content, original)
            obsolete = self.client.post(
                prefix + "/publish",
                json={
                    "expected_hash": candidate["pending_hash"],
                    "assessments": candidate["candidates"],
                },
            )
            self.assertEqual(obsolete.status_code, 409)
            self.assertEqual(self.client.post(prefix + "/extend", json=extension).status_code, 409)
            self.assertEqual(self.client.delete(prefix).status_code, 204)
            self.assertEqual(
                self.client.get("/api/schedule/curriculum", params=query).json()["status"],
                "unmapped",
            )
            self.assertEqual(self.client.get(snapshot).status_code, 404)

    def test_raw_upload_size_type_and_signature_are_checked_before_import(self):
        with patch.object(
            api.service, "refresh_curriculum", AsyncMock(return_value={"id": 1})
        ) as refresh:
            self.assertEqual(
                self.client.put("/api/curricula/1/document", content=b"%PDF-test").status_code, 415
            )
            self.assertEqual(
                self.client.put(
                    "/api/curricula/1/document",
                    content=b"html",
                    headers={"content-type": "application/pdf"},
                ).status_code,
                422,
            )
            with patch.object(api.service, "MAX_PDF_BYTES", 5):
                response = self.client.put(
                    "/api/curricula/1/document",
                    content=b"%PDF-large",
                    headers={"content-type": "application/pdf"},
                )
            self.assertEqual(response.status_code, 413)
            refresh.assert_not_awaited()
            response = self.client.put(
                "/api/curricula/1/document",
                content=b"%PDF-valid",
                headers={"content-type": "application/pdf"},
            )
            self.assertEqual(response.status_code, 200)
            refresh.assert_awaited_once_with(1, uploaded_pdf=b"%PDF-valid")

    def test_public_lookup_is_rate_limited_and_does_not_require_auth_or_fetch(self):
        self.app.dependency_overrides.pop(get_current_user)
        result = {"status": "unmapped", "group_id": "162426", "assessments": []}
        with (
            patch.object(
                api.service, "lookup_curriculum", AsyncMock(return_value=result)
            ) as lookup,
            patch.object(api.service, "fetch_official_document", AsyncMock()) as fetch,
        ):
            response = self.client.get(
                "/api/schedule/curriculum",
                params={
                    "group_id": "162426",
                    "discipline": "Семантические технологии",
                    "lesson_date": "2026-10-09",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result)
        self.assertEqual(lookup.await_args.args[2].isoformat(), "2026-10-09")
        self.rate.assert_awaited_once()
        fetch.assert_not_awaited()

    def test_malformed_date_and_empty_group_never_hit_lookup(self):
        with patch.object(api.service, "lookup_curriculum", AsyncMock()) as lookup:
            for params in (
                {"group_id": "1", "discipline": "Math", "lesson_date": "invalid"},
                {"group_id": "", "discipline": "Math", "lesson_date": "2026-10-09"},
            ):
                self.assertEqual(
                    self.client.get("/api/schedule/curriculum", params=params).status_code, 422
                )
        lookup.assert_not_awaited()

    def test_conflict_and_not_found_status_are_preserved(self):
        with patch.object(
            api.service,
            "get_curriculum",
            AsyncMock(side_effect=api.service.CurriculumNotFoundError("Curriculum not found")),
        ):
            self.assertEqual(self.client.get("/api/curricula/1").status_code, 404)
        with patch.object(
            api.service,
            "refresh_curriculum",
            AsyncMock(side_effect=api.service.CurriculumConflictError("Refresh running")),
        ):
            self.assertEqual(self.client.post("/api/curricula/1/refresh").status_code, 409)

    def test_published_snapshot_has_pdf_type_and_only_accepts_matching_version_in_service(self):
        digest = "a" * 64
        with patch.object(
            api.service, "get_curriculum_pdf", AsyncMock(return_value=b"%PDF-snapshot")
        ) as pdf:
            response = self.client.get(f"/api/schedule/curriculum/documents/1/{digest}.pdf")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        pdf.assert_awaited_once_with(1, digest)
        with patch.object(
            api.service,
            "get_curriculum_pdf",
            AsyncMock(side_effect=api.service.CurriculumNotFoundError("Version not found")),
        ):
            self.assertEqual(
                self.client.get(f"/api/schedule/curriculum/documents/1/{digest}.pdf").status_code,
                404,
            )

    def test_publish_validates_required_evidence_and_hash_before_mutating(self):
        with patch.object(api.service, "publish_curriculum", AsyncMock()) as publish:
            response = self.client.post(
                "/api/curricula/1/publish", json={"expected_hash": "old", "assessments": []}
            )
        self.assertEqual(response.status_code, 422)
        publish.assert_not_awaited()

    def test_extension_accepts_group_only_update_and_serializes_term_dates(self):
        groups = [
            {
                "group_id": "162426",
                "group_name": "ПМ23-1",
                "terms": [{"semester": 8, "start_date": "2027-02-02", "end_date": "2027-07-05"}],
            }
        ]
        with patch.object(
            api.service, "extend_curriculum", AsyncMock(return_value={"id": 1})
        ) as extend:
            body = {"expected_hash": "a" * 64, "groups": groups, "assessments": []}
            self.assertEqual(
                self.client.post("/api/curricula/1/extend", json=body).status_code, 200
            )
        extend.assert_awaited_once_with(1, "a" * 64, [], groups)

    def test_admin_delete_returns_empty_response(self):
        with patch.object(api.service, "delete_curriculum", AsyncMock()) as remove:
            response = self.client.delete("/api/curricula/1")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        remove.assert_awaited_once_with(1)


if __name__ == "__main__":
    unittest.main()
