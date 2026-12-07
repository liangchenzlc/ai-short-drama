"""Closed inputs for extracting a durable frame from an authorized project video."""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from short_drama.schemas.base import Identifier, InputModel, nonblank
from short_drama.schemas.canvas.document.canvas import SourceKey


class ExtractVideoFrame(InputModel):
    project_id: Identifier = Field(description="获准作品 ID；来自当前任务目标。")
    source_kind: Literal["shot_video", "canvas_node"] = Field(
        description="视频来源类型：标准分镜视频 shot_video，或无限画布视频节点 canvas_node。"
    )
    shot_id: Identifier | None = Field(
        default=None, description="source_kind=shot_video 时的真实分镜 ID。"
    )
    canvas_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="source_kind=canvas_node 时的当前获准画布 key。",
    )
    node_id: SourceKey | None = Field(
        default=None, description="source_kind=canvas_node 时的视频节点 key。"
    )
    frame_position: Literal["last", "first", "timestamp"] = Field(
        default="last",
        description="抽取位置：last（默认尾帧）、first（首帧）或 timestamp（指定毫秒）。",
    )
    offset_ms: Annotated[
        int,
        Field(
            strict=True,
            ge=0,
            le=2000,
            description=(
                "frame_position=last 时从片尾回退的毫秒数，默认 80 避开末帧编码或动态模糊。"
            ),
        ),
    ] = 80
    timestamp_ms: Annotated[
        int | None,
        Field(
            strict=True,
            ge=0,
            le=600000,
            description="frame_position=timestamp 时的目标时间点（毫秒）。",
        ),
    ] = None
    create_canvas_node: bool = Field(
        default=True,
        description="仅 canvas_node 生效：是否在原视频节点右侧创建已绑定的图片节点并连线。",
    )
    node_title: Annotated[
        str | None,
        Field(
            min_length=1,
            max_length=120,
            description="可选画布图片节点标题；省略时自动命名为「原标题 · 尾帧/首帧/抽帧」。",
        ),
        AfterValidator(nonblank),
    ] = None

    @model_validator(mode="after")
    def valid_source_and_position(self):
        if self.source_kind == "shot_video":
            if self.shot_id is None or self.canvas_id is not None or self.node_id is not None:
                raise ValueError("shot_video requires shot_id and forbids canvas_id/node_id")
        else:
            if self.canvas_id is None or self.node_id is None or self.shot_id is not None:
                raise ValueError("canvas_node requires canvas_id and node_id and forbids shot_id")
        if self.frame_position == "timestamp":
            if self.timestamp_ms is None:
                raise ValueError("timestamp frame extraction requires timestamp_ms")
        elif self.timestamp_ms is not None:
            raise ValueError("timestamp_ms is only valid when frame_position is timestamp")
        return self
