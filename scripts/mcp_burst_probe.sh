#!/bin/sh
# Burst-probe the production MCP endpoint: 4 rapid pings must not 429.
for i in 1 2 3 4; do
  curl -s -o /dev/null -w "%{http_code} " -X POST \
    https://hansard.realmindsai.com.au/mcp \
    -H "Content-Type: application/json" \
    -H "Accept: application/json, text/event-stream" \
    -d "{\"jsonrpc\":\"2.0\",\"id\":$i,\"method\":\"ping\",\"params\":{}}"
done
echo
