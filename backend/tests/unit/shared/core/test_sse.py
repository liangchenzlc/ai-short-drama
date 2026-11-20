import json

import pytest


@pytest.mark.parametrize("sequence", [0, 9007199254740993])
def test_sse_frames_preserve_json_and_optional_reconnect_id(sequence):
    from short_drama.api.sse import sse_event

    frame = sse_event("agent", {"text": "镜头\n下一行", "seq": "9007199254740993"}, sequence)
    lines = frame.splitlines()
    assert frame.endswith("\n\n")
    assert lines[:-1] == [
        *(["id: 9007199254740993"] if sequence else []),
        "event: agent",
        'data: {"text":"镜头\\n下一行","seq":"9007199254740993"}',
    ]
    assert json.loads(lines[-2].removeprefix("data: ")) == {
        "text": "镜头\n下一行",
        "seq": "9007199254740993",
    }
