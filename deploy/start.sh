#!/bin/sh
# GraphHopperを裏で起動し、準備完了を待ってからアプリを前面プロセスとして起動する
set -e
cd /move/poc

java -Xmx1200m -jar graphhopper-web-11.0.jar server config.yml &

echo "waiting for graphhopper..."
until curl -sf http://localhost:8989/health > /dev/null; do sleep 1; done
echo "graphhopper ready"

exec python3 -X utf8 /move/poc/app/server.py
