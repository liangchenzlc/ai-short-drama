from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import select

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import AIGenerationRecord, AsyncTask
from short_drama.service.creation.storyboard.management.storyboard import ProjectStoryboardService
from short_drama.service.generations.admission.business import GenerationBusinessService
from short_drama.service.generations.admission.generation import AIGenerationService
from short_drama.service.projects.management.project import ProjectService
from tests.support.generation_fixtures import config, generation_session, settings


class MemoryStorage:
    def __init__(self):
        self.count = 0
        self.deleted = []

    def upload(self, _stream, **_kwargs):
        self.count += 1
        return SimpleNamespace(
            storage_locator=f"minio://image/ref-{self.count}.png", version_id="1"
        )

    def download_url(self, locator):
        return f"https://fixture.test/{locator.rsplit('/', 1)[-1]}"

    def delete(self, locator, **_kwargs):
        self.deleted.append(locator)


def png():
    stream = BytesIO()
    Image.new("RGB", (4, 4), "green").save(stream, format="PNG")
    return stream.getvalue()


def workspace(session):
    project = ProjectService(session).create_project({"name": "雨夜"})
    return project.id


def test_storyboard_history_pages_only_requested_shots_and_checks_episode_scope():
    with generation_session() as session:
        config(session, "text")
        project_id = workspace(session)
        task, _ = AIGenerationService(session, settings).create(
            "text",
            {
                "input": {"messages": [{"role": "user", "content": "fixture"}]},
            },
            "history-fixture",
        )
        record = session.scalar(select(AIGenerationRecord))
        record.request_data = {
            "source": {
                "scene": "script_shots",
                "project_id": str(project_id),
            }
        }
        record.response_data = {
            "business_result": {
                "kind": "script_shots",
                "shots": [
                    {"script": f"shot {index}", "source_excerpt": "hidden", "asset_ids": []}
                    for index in range(55)
                ],
            }
        }
        from short_drama.service.generations.runtime.lifecycle import finish

        finish(session.get(AsyncTask, int(task["generation_id"])), "succeeded")
        session.commit()
        service = GenerationBusinessService(session)
        page = service.storyboard_result_page(project_id, task["generation_id"], 20, 20)
        assert page["total"] == 55 and len(page["items"]) == 20
        assert page["items"][0] == {
            "position": 21,
            "title": "",
            "shot_size": None,
            "script": "shot 20",
            "duration_ms": 3000,
            "source_excerpt": "hidden",
            "story_beat": "",
            "asset_ids": [],
            "assets": [],
        }
        assert page["total_duration_ms"] == 55 * 3000 and page["applied"] is None
        assert (
            len(service.storyboard_result_page(project_id, task["generation_id"], 40, 20)["items"])
            == 15
        )
        with pytest.raises(WorkflowError, match="不属于"):
            service.storyboard_result_page(project_id + 1, task["generation_id"])


def test_move_swaps_neighbor_without_client_loading_the_entire_board():
    with generation_session() as session:
        project_id = workspace(session)
        service = ProjectStoryboardService(session)
        version = "1"
        ids = []
        for index in range(3):
            result = service.create(
                project_id,
                {"storyboard_version": version, "script": str(index)},
                str(index),
            )
            version = result["storyboard_version"]
            ids.append(result["shot"]["id"])
        moved = service.move(project_id, ids[0], {"storyboard_version": version, "direction": 1})
        assert [item["id"] for item in service.list(project_id)["items"]] == [
            ids[1],
            ids[0],
            ids[2],
        ]
        assert moved["storyboard_version"] != version
        with pytest.raises(WorkflowError):
            service.move(project_id, ids[0], {"storyboard_version": version, "direction": -1})
