from pydantic import Field, model_validator

from short_drama.schemas.base import Identifier, InputModel, ReadModel


class ScriptReference(InputModel):
    project_id: Identifier = Field(description="剧本所属项目 ID；来自当前获准项目目标。")
    script_id: Identifier | None = Field(
        description=(
            "ProjectScript 身份；使用读取目标返回的 ID。无当前原稿时按契约传 null，不得改用 "
            "ShotScript ID。"
        )
    )
    content_version: Identifier = Field(
        description="ProjectScript 正文版本；必须来自当前剧本读取结果，用于冻结本次读取版本。"
    )
    start: int | None = Field(
        default=None, ge=0, description="可选选区起始字符偏移，包含该位置；须与 end 同时提供。"
    )
    end: int | None = Field(
        default=None, ge=0, description="可选选区结束字符偏移，不包含该位置；须大于 start。"
    )

    @model_validator(mode="after")
    def bounded_selection(self):
        if (self.start is None) != (self.end is None):
            raise ValueError("A selection requires both boundaries")
        if self.start is not None and self.end <= self.start:
            raise ValueError("Selection end must follow start")
        return self


class ScriptProposalRead(ReadModel):
    operation_id: Identifier
    project_id: Identifier
    content_version: Identifier
    script_id: Identifier | None
    start: int
    end: int
    before: str
    after: str
    applied_version: Identifier | None = None
