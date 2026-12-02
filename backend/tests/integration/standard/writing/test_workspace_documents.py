import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from short_drama.core.exceptions import WorkflowError
from short_drama.domain import Project, ProjectWorkspace, WorkspaceSettings
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService
from tests.support.integration.identity import session_factory
from tests.support.workbench_fixtures import new_workbench
from tests.unit.standard.writing.test_workspace_settings import settings_payload

pytestmark = pytest.mark.integration


def test_new_process_reads_mysql_settings_and_story_without_ai(db_session):
    project = new_workbench(db_session)
    service = WorkspaceSettingsService(db_session)
    with db_session.begin():
        row = db_session.get(WorkspaceSettings, project.active_workspace_id)
        row.target_episode_duration_seconds, row.visual_style = 90, "未来画风"
        row.audience_gender = row.audience_age = None
    old = service.get(project.id, project.active_workspace_id)
    saved = service.save(
        project.id,
        project.active_workspace_id,
        settings_payload(
            old,
            source_text="\r\n 载入材料🙂 \t",
            format="series",
            planned_episode_count=24,
            origin="novel",
        ),
    )
    outline = "🙂" * (1024**2 // 4)
    story = StoryDocumentService(db_session).patch(
        project.id,
        project.active_workspace_id,
        {"row_version": 1, "synopsis": "梗概", "global_outline": outline},
    )
    assert service.save(project.id, project.active_workspace_id, settings_payload(saved)) == saved
    environment = os.environ.copy()
    environment["TEST_DATABASE_URL"] = db_session.get_bind().url.render_as_string(
        hide_password=False
    )
    code = """
import hashlib, json, os, sys
from sqlalchemy import create_engine
from short_drama.db.session import configure_mysql
from short_drama.service.creation.writing.settings.settings import WorkspaceSettingsService
from short_drama.service.creation.writing.story.document import StoryDocumentService
from tests.support.integration.identity import session_factory
engine = configure_mysql(create_engine(os.environ['TEST_DATABASE_URL'], hide_parameters=True))
with session_factory(engine)() as session:
    ids = tuple(map(int, sys.argv[1:]))
    settings = WorkspaceSettingsService(session).get(*ids)
    story = StoryDocumentService(session).get(*ids)
    print(json.dumps({
        'source_text': settings.source_text,
        'settings_version': settings.row_version,
        'duration': settings.target_episode_duration_seconds,
        'visual_style': settings.visual_style,
        'audience_gender': settings.audience_gender,
        'audience_age': settings.audience_age,
        'synopsis': story.synopsis,
        'outline_sha256': hashlib.sha256(story.global_outline.encode('utf-8')).hexdigest(),
        'story_version': story.row_version,
    }))
engine.dispose()
"""
    child = subprocess.run(
        [sys.executable, "-c", code, str(project.id), str(project.active_workspace_id)],
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    assert json.loads(child.stdout) == {
        "source_text": "\r\n 载入材料🙂 \t",
        "settings_version": 2,
        "duration": 90,
        "visual_style": "未来画风",
        "audience_gender": None,
        "audience_age": None,
        "synopsis": "梗概",
        "outline_sha256": hashlib.sha256(outline.encode("utf-8")).hexdigest(),
        "story_version": story.row_version,
    }
    with db_session.begin():
        assert db_session.get(Project, project.id).row_version == project.row_version
        assert db_session.get(ProjectWorkspace, project.active_workspace_id).episodes_version == 1


@pytest.mark.parametrize("kind", ["settings", "story"])
def test_mysql_competing_saves_have_one_winner_and_no_partial_write(db_session, kind):
    project = new_workbench(db_session)
    factory = session_factory(db_session.get_bind())
    barrier = Barrier(2)
    settings = WorkspaceSettingsService(db_session).get(project.id, project.active_workspace_id)

    def save(text):
        with factory() as session:
            barrier.wait(timeout=10)
            try:
                if kind == "settings":
                    row = WorkspaceSettingsService(session).save(
                        project.id,
                        project.active_workspace_id,
                        settings_payload(
                            settings,
                            source_text=text,
                            visual_style="国风水墨" if text == "甲" else "写实电影",
                        ),
                    )
                    return "saved", row.row_version, row.source_text
                row = StoryDocumentService(session).patch(
                    project.id,
                    project.active_workspace_id,
                    {"row_version": 1, "synopsis": text, "global_outline": text},
                )
                return "saved", row.row_version, row.synopsis
            except WorkflowError as error:
                return "conflict", error.status_code, error.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(save, ["甲", "乙"]))
    winner = next(result for result in results if result[0] == "saved")
    assert winner[1] == 2
    assert sum(result[0] == "saved" for result in results) == 1
    assert sum(result[0] == "conflict" and result[1] == 409 for result in results) == 1
    if kind == "settings":
        current = WorkspaceSettingsService(db_session).get(project.id, project.active_workspace_id)
        assert current.source_text == winner[2]
        assert current.visual_style == ("国风水墨" if winner[2] == "甲" else "写实电影")
    else:
        current = StoryDocumentService(db_session).get(project.id, project.active_workspace_id)
        assert current.synopsis == current.global_outline == winner[2]
    assert current.row_version == 2
