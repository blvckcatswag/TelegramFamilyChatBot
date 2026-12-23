import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("environment, expected", [("", "production"), ("development", "development")])
def test_startup_with_sentry(environment, expected):
    """Проверяем окружение SDK без запуска polling и отправки событий."""
    subprocess.run(
        [sys.executable, "-c", "import main; assert main.sentry_sdk.is_initialized(); "
         f"assert main.sentry_sdk.get_client().options['environment'] == {expected!r}"],
        env={**os.environ, "SENTRY_DSN": "https://public@example.invalid/1",
             "SENTRY_ENVIRONMENT": environment},
        check=True,
        timeout=60,
    )
