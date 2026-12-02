import hashlib
import subprocess
from datetime import timedelta
from pathlib import PurePath

from sqlalchemy import select

from short_drama.agent.context.media import MAX_INPUT_BYTES, inspect_attachment
from short_drama.core.exceptions import StorageUnavailable, WorkflowError
from short_drama.core.identity import require_actor
from short_drama.domain import ProjectPromptUpload
from short_drama.schemas.projects.management.prompt import PromptUploadRead
from short_drama.service.base import BaseService, utcnow
from short_drama.service.media.files.storage import StorageService
from short_drama.utils.snowflake import next_id


class PromptUploads(BaseService):
    model = ProjectPromptUpload

    def __init__(self, session, storage):
        super().__init__(session)
        self.storage = storage

    def prepare_file(self, stream, filename):
        owner = require_actor(self.session).user_id
        name = PurePath(filename.replace("\\", "/")).name[:255]
        data = stream.read(MAX_INPUT_BYTES["video"] + 1)
        if len(data) > MAX_INPUT_BYTES["video"]:
            raise WorkflowError("invalid_agent_attachment", "单个附件不能超过 50 MiB", 422)
        try:
            kind, mime, text, metadata = inspect_attachment(data, name, self.storage.settings)
            if not 0 < len(data) <= MAX_INPUT_BYTES[kind]:
                raise ValueError("文件超过此类附件的体积限制")
        except UnicodeDecodeError:
            raise WorkflowError(
                "invalid_agent_attachment", "原文须使用 UTF-8 或 GB18030 编码", 422
            ) from None
        except subprocess.TimeoutExpired:
            raise WorkflowError(
                "invalid_agent_attachment", "文件检测超时，请替换文件后重试", 422
            ) from None
        except (ValueError, RuntimeError) as error:
            raise WorkflowError("invalid_agent_attachment", f"无法添加附件：{error}", 422) from None
        location, identifier = self.storage.upload_location(mime), next_id()
        with self._transaction():
            self.session.add(
                ProjectPromptUpload(
                    id=identifier,
                    owner_user_id=owner,
                    storage_locator=location.locator,
                    expires_at=utcnow() + timedelta(hours=24),
                    facts={},
                )
            )
        with self._transaction():
            row = self.session.get(ProjectPromptUpload, identifier, with_for_update=True)
            stream.seek(0)
            self.storage.storage.put(location.bucket, location.object_name, stream, len(data), mime)
            row.facts = dict(
                kind=kind,
                mime=mime,
                name=name,
                size=len(data),
                checksum=hashlib.sha256(data).hexdigest(),
                text=text,
                metadata=metadata,
            )
        return PromptUploadRead(
            upload_id=identifier,
            kind=kind,
            text_characters=sum(not char.isspace() for char in (text or "")),
        )

    def prepared_locked(self, owner, identifiers):
        if not identifiers:
            return {}
        rows = self.session.scalars(
            select(ProjectPromptUpload)
            .where(
                ProjectPromptUpload.owner_user_id == owner,
                ProjectPromptUpload.id.in_(identifiers),
                ProjectPromptUpload.expires_at > utcnow(),
            )
            .order_by(ProjectPromptUpload.id)
            .with_for_update()
        ).all()
        if len(rows) != len(identifiers) or any(not row.facts for row in rows):
            raise WorkflowError(
                "prompt_upload_unavailable", "有尚未就绪或已过期的文件，请移除后重传", 422
            )
        return {row.id: row for row in rows}


def cleanup_prompt_uploads(factory, storage, settings):
    files = StorageService(storage, settings)
    with factory.begin() as session:
        expired = session.scalars(
            select(ProjectPromptUpload)
            .where(
                ProjectPromptUpload.expires_at <= utcnow(),
            )
            .order_by(ProjectPromptUpload.expires_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for row in expired:
            try:
                files.delete(row.storage_locator)
            except StorageUnavailable:
                continue
            session.delete(row)
