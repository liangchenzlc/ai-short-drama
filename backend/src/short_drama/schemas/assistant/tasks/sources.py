from short_drama.schemas.base import Identifier, ReadModel


class WorkbenchTaskSource(ReadModel):
    conversation_id: Identifier
    task_ids: list[Identifier]
    cursor: int
