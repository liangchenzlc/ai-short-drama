"""The retired ordinary-creation candidate protocol cannot adopt into a workspace."""

from short_drama.core.exceptions import WorkflowError


def adopt_native_locked(session, creation, artifact, values, *, settings=None, storage=None):
    """The caller owns project/author/workspace checks and the existing transaction."""
    if artifact.kind == "extraction_candidate":
        raise WorkflowError(
            "agent_artifact_retired", "Asset extraction candidates can no longer be adopted", 409
        )
    if artifact.kind == "storyboard_candidate":
        raise WorkflowError(
            "storyboard_source_unavailable", "助手分镜采用能力本轮延期，请使用普通生成结果采用", 409
        )
    raise WorkflowError(
        "assistant_creation_tools_deferred",
        "创作助手候选采用本轮延期，请使用普通生成结果采用",
        409,
    )
