"""Run the Circulation Desk MCP server over stdio."""

import os

from .api_client import ApiClient
from .server import create_server


def main() -> None:
    api = ApiClient(os.environ.get("API_URL") or "http://localhost:3000")
    create_server(api).run()


if __name__ == "__main__":
    main()
