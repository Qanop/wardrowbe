from unittest.mock import patch

import pytest

from app.config import get_settings
from app.services.ai_service import AIService


@pytest.mark.parametrize(
    ("url", "gets_key"),
    [
        ("https://ai.example.com/v1", True),
        ("https://AI.example.com:443/other", True),
        ("http://ai.example.com/v1", False),
        ("https://ai.example.com:8443/v1", False),
        ("https://ai.example.com.evil.test/v1", False),
        ("https://ai.example.com@evil.test/v1", False),
    ],
)
def test_the_server_key_only_goes_to_the_server_it_was_configured_for(url, gets_key):
    settings = get_settings().model_copy(
        update={
            "ai_enabled": True,
            "ai_base_url": "https://ai.example.com/v1",
            "ai_api_key": "server-key",
        }
    )
    with patch("app.services.ai_service.get_settings", return_value=settings):
        service = AIService(endpoints=[{"url": url}])

    assert ("Authorization" in service._get_headers(url)) is gets_key
