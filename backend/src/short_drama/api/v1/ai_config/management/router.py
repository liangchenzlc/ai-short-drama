from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    Path,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.routing import APIRoute
from pydantic import ValidationError

from short_drama.api.dependencies.ai_config import get_ai_config_service
from short_drama.core.exceptions import WorkflowError
from short_drama.core.identity import require_actor
from short_drama.schemas.ai_config.discovery.catalog import (
    ModelDiscoveryRead,
    ModelDiscoveryRequest,
)
from short_drama.schemas.ai_config.management.bundles import (
    BundleExport,
    BundleImport,
    BundleImported,
    BundlePreview,
)
from short_drama.schemas.ai_config.management.models import (
    AIModelConfigDefault,
    AIModelConfigOptions,
    AIModelConfigRead,
    AIModelConfigToggle,
    ConfigureModels,
    ConfigureModelsRead,
    ProviderConnectionRead,
)
from short_drama.schemas.base import Identifier
from short_drama.schemas.common import PageResponse
from short_drama.service.ai_config.discovery.catalog import ModelDiscoveryService
from short_drama.service.ai_config.management.bundle_codec import FILE_LIMIT, SCHEMA, invalid
from short_drama.service.ai_config.management.bundles import (
    export_models,
    import_models,
    preview_models,
)
from short_drama.service.ai_config.management.configure import configure_models
from short_drama.service.ai_config.management.models import AIModelConfigService
from short_drama.service.identity.authentication.auth import AuthService

router = APIRouter(prefix="/ai-model-configs", tags=["AI model configurations"])
ConfigService = Annotated[AIModelConfigService, Depends(get_ai_config_service)]
ConfigId = Annotated[Identifier, Path(description="Decimal Snowflake identifier")]


@router.get("/options", response_model=AIModelConfigOptions)
def model_options(service: ConfigService, service_type: Literal["text", "image", "video", "audio"]):
    return service.options(service_type)


IdempotencyKey = Annotated[str, Header(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_:-]+$")]


@router.get("/counts", response_model=dict[str, int])
def model_counts(service: ConfigService):
    return service.counts()


@router.get("/connections", response_model=list[ProviderConnectionRead])
def connections(service: ConfigService):
    return service.list_connections()


@router.post("/configure", response_model=ConfigureModelsRead)
def configure(payload: ConfigureModels, service: ConfigService, idempotency_key: IdempotencyKey):
    return configure_models(service, payload, idempotency_key)


@router.post("/discover-models", response_model=ModelDiscoveryRead)
def discover_models(payload: ModelDiscoveryRequest, request: Request, service: ConfigService):
    return ModelDiscoveryService(request.app.state.settings, service).discover(payload)


@router.get("", response_model=PageResponse[AIModelConfigRead])
def list_configs(
    service: ConfigService,
    service_type: Annotated[Literal["text", "image", "video", "audio"] | None, Query()] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    connection_id: Annotated[Identifier | None, Query()] = None,
):
    filters = {}
    if service_type is not None:
        filters["service_type"] = service_type
    if connection_id is not None:
        filters["connection_id"] = connection_id
    return service.list(offset=offset, limit=limit, filters=filters)


@router.get("/bundles/schema", response_model=dict)
def bundle_schema():
    return SCHEMA


@router.post("/bundles/export", response_class=Response)
def export_bundle(payload: BundleExport, request: Request, service: ConfigService):
    if payload.mode == "encrypted":
        _limit_bundle(request, service)
    return Response(
        export_models(service, payload),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="model-config-v1.json"',
            "Cache-Control": "no-store",
        },
    )


class BundleUploadRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def capped(request):
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > FILE_LIMIT + SELECTION_LIMIT + 16 * 1024:
                    raise WorkflowError("model_bundle_too_large", "配置包上传超出大小限制", 413)
                body.extend(chunk)

            async def receive():
                return {"type": "http.request", "body": bytes(body)}

            return await handler(Request(request.scope, receive))

        return capped


SELECTION_LIMIT = 1024 * 1024
bundle_upload = APIRouter(route_class=BundleUploadRoute)


@bundle_upload.post("/bundles/preview", response_model=BundlePreview)
def preview_bundle(
    request: Request,
    response: Response,
    service: ConfigService,
    file: Annotated[UploadFile, File()],
    passphrase: Annotated[str | None, Form(max_length=1024)] = None,
):
    _limit_bundle(request, service)
    response.headers["Cache-Control"] = "no-store"
    return preview_models(service, _bundle_contents(file), passphrase)


@bundle_upload.post("/bundles/import", response_model=BundleImported)
def import_bundle(
    request: Request,
    response: Response,
    service: ConfigService,
    idempotency_key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
    selection: Annotated[str, Form(max_length=SELECTION_LIMIT)],
    passphrase: Annotated[str | None, Form(max_length=1024)] = None,
):
    _limit_bundle(request, service)
    try:
        payload = BundleImport.model_validate_json(selection)
    except ValidationError:
        raise invalid("导入选择") from None
    response.headers["Cache-Control"] = "no-store"
    return import_models(service, _bundle_contents(file), passphrase, payload, idempotency_key)


router.include_router(bundle_upload)


def _bundle_contents(file):
    content = file.file.read(FILE_LIMIT + 1)
    if len(content) > FILE_LIMIT:
        raise invalid("文件大小（最多 6 MiB）")
    return content


def _limit_bundle(request, service):
    owner = require_actor(service.session).user_id
    AuthService(request.app.state.session_factory, request.app.state.settings).limit(
        "model_bundle",
        owner,
        maximum=20,
        seconds=60,
    )


@router.get("/{config_id}", response_model=AIModelConfigRead)
def get_config(config_id: ConfigId, service: ConfigService):
    return service.get(config_id)


@router.get("/{config_id}/capabilities")
def get_capabilities(config_id: ConfigId, service: ConfigService):
    return service.capabilities(config_id)


@router.patch("/{config_id}", response_model=AIModelConfigRead)
def update_config(config_id: ConfigId, payload: AIModelConfigToggle, service: ConfigService):
    return service.set_enabled(config_id, payload.enabled, payload.row_version)


@router.delete("/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_config(
    config_id: ConfigId,
    service: ConfigService,
    row_version: Annotated[Identifier, Query(description="Last observed configuration version")],
):
    service.delete(config_id, row_version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{config_id}/default", response_model=AIModelConfigRead)
def set_default(config_id: ConfigId, payload: AIModelConfigDefault, service: ConfigService):
    return service.set_default(config_id, payload.row_version)
