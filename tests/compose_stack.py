import os
import subprocess
from functools import cached_property
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]


def pytest_addoption(parser):
    parser.addoption(
        "--compose-e2e",
        action="store_true",
        help="Start an isolated Compose project for the E2E and database tests.",
    )


class ComposeStack:
    def __init__(self):
        self.project = f"platform-e2e-{uuid4().hex[:12]}"
        self.db_password = uuid4().hex

    def run(self, *args, capture_stdout=False):
        return subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                self.project,
                "--env-file",
                ".env.example",
                "-f",
                "compose.yaml",
                "-f",
                "tests/compose.test.yaml",
                *args,
            ],
            cwd=ROOT,
            env={
                **os.environ,
                "DB_NAME": "e2e",
                "DB_USER": "e2e",
                "DB_PASSWORD": self.db_password,
                "APP_PORT": "127.0.0.1:0",
                "AI_API_KEY": "",
                "AI_BASE_URL": "http://127.0.0.1:1/v1",
                "AI_MODEL": "test",
            },
            check=True,
            stdout=subprocess.PIPE if capture_stdout else None,
            text=True,
        )

    @cached_property
    def base_url(self):
        address = self.run("port", "api", "8000", capture_stdout=True).stdout.strip()
        return f"http://{address}"

    @cached_property
    def database_url(self):
        address = self.run("port", "db", "5432", capture_stdout=True).stdout.strip()
        return f"postgresql+psycopg://e2e:{self.db_password}@{address}/e2e"

    def make_admin(self, login):
        self.run("exec", "-T", "api", "python", "-m", "auth.make_admin", login)


@pytest.fixture(scope="session")
def compose_stack(pytestconfig):
    if not pytestconfig.getoption("--compose-e2e"):
        pytest.skip("Run with --compose-e2e to start the Docker Compose project")
    stack = ComposeStack()
    try:
        stack.run("up", "--build", "--wait", "--wait-timeout", "120")
        yield stack
    finally:
        stack.run("down", "--volumes", "--rmi", "local")
