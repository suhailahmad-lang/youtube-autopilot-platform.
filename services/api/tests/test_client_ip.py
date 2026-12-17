from starlette.requests import Request

from app.client_ip import get_client_ip


def _request(peer: str, forwarded: str = "") -> Request:
    headers = []
    if forwarded:
        headers.append((b"x-forwarded-for", forwarded.encode("ascii")))
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": headers,
            "client": (peer, 12345),
            "server": ("testserver", 80),
        }
    )


def test_untrusted_peer_cannot_spoof_forwarded_ip() -> None:
    request = _request("203.0.113.9", "198.51.100.7")
    assert get_client_ip(request, "10.0.0.0/8") == "203.0.113.9"


def test_trusted_proxy_uses_first_untrusted_address_from_right() -> None:
    request = _request(
        "10.0.0.2",
        "192.0.2.123, 198.51.100.8, 10.0.0.1",
    )
    assert get_client_ip(request, "10.0.0.0/8") == "198.51.100.8"


def test_missing_or_invalid_forwarded_values_fall_back_to_peer() -> None:
    request = _request("10.0.0.2", "not-an-ip, ")
    assert get_client_ip(request, "10.0.0.0/8") == "10.0.0.2"
