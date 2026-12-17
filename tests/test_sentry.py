import os
import subprocess
import sys


def test_startup_with_sentry():
    """Exercise production initialization without polling Telegram."""
    subprocess.run(
        [sys.executable, "-c", "import main; assert main.sentry_sdk.is_initialized()"],
        env={**os.environ, "SENTRY_DSN": "https://public@example.invalid/1"},
        check=True,
        timeout=60,
    )
