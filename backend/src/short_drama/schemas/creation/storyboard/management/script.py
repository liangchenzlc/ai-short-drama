from typing import Annotated, Literal

from pydantic import Field

ShotSizeEnum = Literal[
    "full_shot", "medium_shot", "close_up", "extreme_close_up", "wide_shot", "two_shot"
]
ShotTitle = Annotated[str, Field(max_length=255)]
ShotDetails = dict[
    Literal["camera_angle", "camera_movement"],
    Annotated[str, Field(max_length=4000)],
]
