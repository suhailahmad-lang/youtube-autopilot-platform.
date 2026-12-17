from types import SimpleNamespace

import pytest

from app.email_delivery import _validated_web_app_url


def settings(url: str, app_env: str = "development"):
    return SimpleNamespace(web_app_url=url, app_env=app_env)


@pytest.mark.parametrize("url", ["http://localhost:8080", "http://127.0.0.1:8080", "http://[::1]:8080"])
def test_personal_development_accepts_loopback_http(url):
    assert _validated_web_app_url(settings(url)) == url


def test_production_requires_https_even_for_localhost():
    with pytest.raises(RuntimeError, match="HTTPS"):
        _validated_web_app_url(settings("http://localhost:8080", "production"))


@pytest.mark.parametrize("url", ["http://example.com", "http://192.168.1.10:8080", "javascript://localhost"])
def test_non_loopback_or_unsafe_http_is_rejected(url):
    with pytest.raises(RuntimeError):
        _validated_web_app_url(settings(url))


def test_https_is_accepted():
    assert _validated_web_app_url(settings("https://app.example.com/")) == "https://app.example.com"


def test_url_credentials_are_rejected():
    with pytest.raises(RuntimeError, match="credentials"):
        _validated_web_app_url(settings("https://user:pass@app.example.com"))
