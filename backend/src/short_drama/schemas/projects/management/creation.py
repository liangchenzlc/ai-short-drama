"""作品创建与重命名；归属、版本与审计信息由服务端管理。"""

from typing import Annotated, Literal

from pydantic import StringConstraints

from short_drama.schemas.base import Identifier, InputModel

ProjectName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ProjectCreateRequest(InputModel):
    workspace_mode: Literal["standard", "infinite_canvas"] = "standard"
    name: ProjectName


class ProjectPatchRequest(InputModel):
    row_version: Identifier
    name: ProjectName
