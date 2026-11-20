from pydantic import Field, field_validator

from short_drama.schemas.base import Identifier, InputModel


class ShotAssetsReplace(InputModel):
    row_version: Identifier
    asset_ids: list[Identifier] = Field(max_length=100)

    @field_validator("asset_ids")
    @classmethod
    def unique_assets(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("asset_ids must not contain duplicates")
        return value
