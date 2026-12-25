"""Export the composed contract without touching a workspace or opening SQLite."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sqlalchemy.engine import Engine

from app.bootstrap.api import create_app
from app.modules.hosted_access.application.ui_contracts import SubscriptionUsage
from app.platform.hosted_contracts.ui_states import StorageUsage


def export() -> str:
    with TemporaryDirectory(prefix="epm-openapi-") as directory:
        root = Path(directory)
        workspace = root / "never-created"
        config = root / "config.json"
        config.write_text(json.dumps({"localWorkspacePath": str(workspace)}))
        with patch.object(Engine, "connect", side_effect=AssertionError("OpenAPI opened SQLite")):
            schema = create_app(config).openapi()
        if workspace.exists():
            raise AssertionError("OpenAPI initialized a workspace")
        operations = [
            operation["operationId"]
            for path in schema["paths"].values()
            for method, operation in path.items()
            if method in {"get", "post", "put", "patch", "delete", "head", "options"}
        ]
        if len(operations) != len(set(operations)):
            raise AssertionError("OpenAPI operation IDs must be unique")
        return json.dumps(schema, sort_keys=True, indent=2) + "\n"


def hosted_usage() -> str:
    """Hosted-only contracts stay outside the local business API."""
    schemas = {
        model.__name__: model.model_json_schema(mode="serialization")
        for model in (SubscriptionUsage, StorageUsage)
    }
    return json.dumps({"openapi": "3.1.0", "paths": {}, "components": {"schemas": schemas}})


if __name__ == "__main__":
    print(hosted_usage() if "--hosted-usage" in sys.argv else export(), end="")
