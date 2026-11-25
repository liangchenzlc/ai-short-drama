from short_drama.core.config import Settings
from short_drama.main import create_app


def test_generation_openapi_describes_new_replayed_and_control_receipts():
    schema = create_app(Settings(_env_file=None)).openapi()
    root = "/api/v1/ai/generations"
    paths = schema["paths"]

    def response(path, method, code):
        return paths[root + path][method]["responses"][code]["content"]["application/json"][
            "schema"
        ]

    task = {"$ref": "#/components/schemas/GenerationTaskRead"}
    for path in ("/image", "/video", "/audio", "/text", "/{generation_id}/retry"):
        assert response(path, "post", "202") == response(path, "post", "200") == task
    for path in ("cancel", "resume"):
        assert response(f"/{{generation_id}}/{path}", "post", "200") == task
    assert response("/by-idempotency-key", "get", "200")["anyOf"] == [task, {"type": "null"}]
    assert response("/{generation_id}", "get", "200")["$ref"].endswith("/GenerationDetailRead")
    assert response("/{generation_id}/records", "get", "200")["$ref"].endswith(
        "/GenerationRecordsRead"
    )
    page_ref = response("", "get", "200")["$ref"].split("/")[-1]
    fields = schema["components"]["schemas"]
    assert fields[page_ref]["properties"]["items"]["items"] == task
    assert fields["GenerationTaskRead"]["properties"]["generation_id"]["type"] == "string"
    assert fields["GenerationDetailRead"]["properties"]["result"]["$ref"].endswith(
        "/GenerationResultRead"
    )
