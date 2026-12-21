import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.fixture
def restore_node_migrations():
    yield
    MigrationExecutor(connection).migrate([("node_mgmt", "0053_controller_uninstall_version")])
