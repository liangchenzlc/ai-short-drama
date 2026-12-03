from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from short_drama.agent.tools.context.propose_subjects import SubjectCandidates
from short_drama.service.assistant.operations.creative import incomplete_creative_delivery
from short_drama.service.assistant.operations.media_settlement import _settle_media


def test_missing_native_media_keeps_reservation_for_reconciliation():
    intent = SimpleNamespace(
        id=42, generation_task_id=12, status="submitted", reservation_state="reserved"
    )
    _settle_media(Mock(scalar=Mock(return_value=None)), 1, None, intent, None)
    assert intent.status == "unknown" and intent.reservation_state == "reserved"
    assert intent.error["code"] == "assistant_media_record_missing"


@pytest.mark.parametrize("receipt_id,missing", [(None, True), (123, False)])
def test_subject_delivery_requires_receipt_including_empty_results(receipt_id, missing):
    task = SimpleNamespace(
        id=11, applied_input_revision=2, effective_state={"creative_route": {"action": "subjects"}}
    )
    assert (
        bool(incomplete_creative_delivery(Mock(scalar=Mock(return_value=receipt_id)), task))
        is missing
    )
    assert SubjectCandidates(candidates=[]).candidates == []
