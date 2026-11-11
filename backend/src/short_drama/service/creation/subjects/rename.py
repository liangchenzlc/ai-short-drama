from short_drama.core.exceptions import WorkflowError
from short_drama.dao.creation.subjects.subject import SubjectDAO
from short_drama.schemas.creation.writing.script.documents import writing_text
from short_drama.service.creation.writing.episodes.episode import EpisodeService


class SubjectRenameService:
    def __init__(self, session):
        self.dao = SubjectDAO(session)
        self.episodes = EpisodeService(session)

    def replace_locked(self, workspace_id, old_name, new_name):
        """Caller owns the current workspace's project lock and atomic transaction."""
        for episode in self.dao.script_matches(workspace_id, old_name):
            script = episode.script.replace(old_name, new_name)
            try:
                writing_text(script)
            except ValueError:
                raise WorkflowError(
                    "validation_error", "替换后的正文不能超过 1 MiB（UTF-8）", 422
                ) from None
            self.episodes.replace_script_mentions_locked(
                episode,
                script,
                row_version=episode.row_version,
                old_name=old_name,
                new_name=new_name,
            )
