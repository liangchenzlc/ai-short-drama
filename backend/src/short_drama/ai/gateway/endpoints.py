"""Normalize provider endpoint paths for both ordinary and tool requests."""

from urllib.parse import urlsplit, urlunsplit

from short_drama.ai.gateway.transport import validated_url


def is_ark_host(host: str) -> bool:
    return host.startswith("ark.") and host.endswith(".volces.com")


def endpoint(base_url, suffix, adapter):
    parts = urlsplit(validated_url(base_url.strip()))
    path = parts.path.rstrip("/")
    if adapter.startswith("dashscope_"):
        # Compatible-mode is a text endpoint, not the native media root.
        for marker in ("/compatible-mode", "/api/v1"):
            if marker in path:
                path = path.split(marker, 1)[0]
                break
        path += "/api/v1"
    else:
        for ending in (
            "/tts/voice_design",
            "/audio/speech",
            "/chat/completions",
            "/responses",
            "/images/generations",
            "/images/edits",
            "/contents/generations/tasks",
            "/videos/generations",
        ):
            if path.endswith(ending):
                path = path[: -len(ending)]
                break
        if not path:
            native_v3 = (
                adapter.startswith("ark_")
                or suffix == "/tts/voice_design"
                or is_ark_host(parts.hostname or "")
            )
            path = "/api/v3" if native_v3 else "/v1"
    return urlunsplit((parts.scheme, parts.netloc, path + suffix, "", ""))
