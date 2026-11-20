"""Legacy whole-script output admission awaits the stable Episode generation source."""

from short_drama.core.exceptions import WorkflowError
from short_drama.utils.snowflake import next_id


class GenerationService:
    def __init__(self, session):
        self.session = session

    @staticmethod
    def allocate_batch_id():
        return next_id()

    def generate_shots(self, script_id, contents, model_id=None, batch_id=None):
        raise WorkflowError(
            "storyboard_source_unavailable",
            "Storyboard generation is awaiting stable episode ownership",
            409,
        )
