# Installation guide

## Prerequisites

- Python **3.13** or newer
- [uv](https://docs.astral.sh/uv/) (recommended) or pip
- A free Copernicus Data Space account for downloads:
  <https://dataspace.copernicus.eu/>

## Install with uv

```bash
git clone <repository-url>
cd copernicus-mcp
uv venv -p 3.13
uv pip install -e ".[dev]"      # omit [dev] for runtime only
```

## Install with pip

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Configure authentication

Pick one of the following (token-based is recommended):

```bash
# Option A: refresh token (recommended) - from the CDSE account dashboard
export COPERNICUS_REFRESH_TOKEN="<your-refresh-token>"

# Option B: static access token
export COPERNICUS_ACCESS_TOKEN="<your-access-token>"

# Option C: account credentials (password grant)
export COPERNICUS_USERNAME="<your-email>"
export COPERNICUS_PASSWORD="<your-password>"
```

Optional:

```bash
export COPERNICUS_DOWNLOAD_DIR=~/data/copernicus   # default: ./downloads
export COPERNICUS_MAX_CONCURRENT_DOWNLOADS=3
```

## Verify the install

```bash
copernicus-mcp --version
pytest            # should report all tests passing
```

## Register with an MCP client

```json
{
  "mcpServers": {
    "copernicus": {
      "command": "copernicus-mcp",
      "env": {
        "COPERNICUS_REFRESH_TOKEN": "<your-refresh-token>"
      }
    }
  }
}
```

If the command is not on the client's PATH, use the absolute path to the
`copernicus-mcp` binary inside the virtual environment
(e.g. `/path/to/copernicus-mcp/.venv/bin/copernicus-mcp`), or run
`python -m copernicus_mcp` with the interpreter from the venv.

## HTTP transport

```bash
copernicus-mcp --transport http --host 127.0.0.1 --port 8000
```

## Docker

```bash
docker build -t copernicus-mcp .
docker run -i --rm -e COPERNICUS_REFRESH_TOKEN=<token> copernicus-mcp
```

See `docker-compose.yml` for a service definition with a persistent download
volume.

## Troubleshooting

- **`Authentication required`** — set one of the auth environment variables;
  downloads always need a token, search does not.
- **`Authentication failed (HTTP 401)`** — the refresh token may be expired or
  revoked; re-issue it from the CDSE dashboard.
- **Tool calls succeed but downloads stay `queued`** — they wait for a free
  download slot (`COPERNICUS_MAX_CONCURRENT_DOWNLOADS`).
- **Debug logging** — `copernicus-mcp --log-level DEBUG` (logs go to stderr so
  the MCP stdio stream stays clean).

## Uninstall

```bash
uv pip uninstall copernicus-mcp   # or: pip uninstall copernicus-mcp
rm -rf .venv
```
