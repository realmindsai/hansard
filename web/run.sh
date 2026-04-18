#!/usr/bin/env bash
set -e
cd /tank/code/hansard
exec uv run uvicorn web.app.main:app --host 127.0.0.1 --port 8200 --workers 2
