"""Retired extraction cannot create assets; original generation records remain readable."""

import copy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from short_drama.agent.native.adoption import adopt_native_locked
from short_drama.core.exceptions import WorkflowError
from short_drama.domain import AIGenerationRecord, Asset, Subject
from short_drama.schemas.generations.admission.generation import TextGenerationCreate
from short_drama.service.generations.admission.business import GenerationBusinessService
from short_drama.service.generations.admission.generation import AIGenerationService
from tests.support.generation_fixtures import config, generation_session, settings


def test_new_extraction_admission_is_rejected():
    with pytest.raises(ValidationError):
        TextGenerationCreate.model_validate(
            {
                "source": {
                    "scene": "script_assets",
                    "project_id": "1",
                    "script_id": "2",
                    "content_version": "1",
                }
            }
        )


def test_retired_extraction_raw_record_survives_without_business_projection():
    with generation_session() as session:
        config(session, "text")
        AIGenerationService(session, settings).create(
            "text", {"input": {"messages": [{"role": "user", "content": "original"}]}}, "old-record"
        )
        with session.begin():
            record = session.scalar(select(AIGenerationRecord))
            record.request_data = {
                "source": {"scene": "script_assets", "project_id": "1"},
                "source_snapshot": {
                    "content": "original screenplay",
                    "extraction": {"kinds": ["character"]},
                },
            }
            record.text_content = '{"schema_version":1,"items":[]}'
            record.response_data = {"finish_reason": "stop", "provider_field": "original"}
            session.flush()
            frozen = (
                copy.deepcopy(record.request_data),
                record.text_content,
                copy.deepcopy(record.response_data),
            )
            assert (
                GenerationBusinessService(session).save_text_result(record.task_id, record.id)
                is None
            )
            assert (record.request_data, record.text_content, record.response_data) == frozen
            assert session.scalar(select(func.count()).select_from(Asset)) == 0
            assert session.scalar(select(func.count()).select_from(Subject)) == 0


def test_old_native_extraction_candidate_cannot_be_adopted():
    with pytest.raises(WorkflowError) as error:
        adopt_native_locked(None, None, SimpleNamespace(kind="extraction_candidate"), {})
    assert error.value.code == "agent_artifact_retired"
