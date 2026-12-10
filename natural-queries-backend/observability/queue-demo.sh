#!/usr/bin/env bash
# Live queue demo against the compose stack (docker compose up -d --build first).
# Happy path, idempotency, kill -9 of the worker mid-job, retries into the DLQ,
# and a poison message. Prints a transcript; see docs/queue-evidence.md.
cd "$(dirname "$0")"
API=http://localhost:18000
mode() { docker compose exec -T mock-llm python -c "import urllib.request as u; print(u.urlopen(u.Request('http://localhost:9000/mode', data=b'{\"mode\": \"$1\"}', method='POST')).read().decode())"; }
enq() { curl -s -X POST $API/story/jobs -H 'content-type: application/json' -d "$1"; }
status() { curl -s $API/story/jobs/$1 | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["status"], "attempts="+str(d["attempts"]), (d.get("error") or "")[:80])'; }
waitfor() { for i in $(seq 1 ${3:-90}); do s=$(curl -s $API/story/jobs/$1 | python3 -c 'import sys,json; print(json.load(sys.stdin)["status"])'); [ "$s" = "$2" ] && return 0; sleep 1; done; return 1; }
redis() { docker compose exec -T redis redis-cli "$@"; }
ts() { date -u +%H:%M:%S; }

echo "## 1. Happy path: 12 distinct jobs"; mode ok
ids=()
for d in beginner intermediate advanced; do for e in well_locations chemical_analysis; do for m in single multi; do
  id=$(enq "{\"mode\":\"$m\",\"elements\":[\"$e\"],\"skills\":[\"basic_select\",\"joins\"],\"difficulty\":\"$d\"}" | python3 -c 'import sys,json; print(json.load(sys.stdin)["job_id"])'); ids+=($id)
done; done; done
for id in "${ids[@]}"; do waitfor $id succeeded 30; echo "$id $(status $id)"; done
echo; echo "## 2. Idempotency: same body twice, then with Idempotency-Key"
enq '{"mode":"single","elements":["water_quality"],"skills":["aggregates"]}'; echo
enq '{"mode":"single","elements":["water_quality"],"skills":["aggregates"]}'; echo
echo "BYOK on the queue:"; curl -s -X POST $API/story/jobs -H 'content-type: application/json' -d '{"mode":"single","elements":["water_quality"],"skills":["aggregates"],"apiKey":"sk-x"}' -w ' HTTP %{http_code}\n'

echo; echo "## 3. Kill the worker mid-job (SIGKILL), restart, watch recovery"; mode slow
id=$(enq '{"mode":"single","elements":["drilling_info"],"skills":["temporal_analysis"],"difficulty":"advanced"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["job_id"])')
waitfor $id running 20; echo "$(ts) job $id: $(status $id)"
echo "$(ts) PEL before kill:"; redis XPENDING nq:story:jobs nq-story-workers
docker kill -s KILL nq-obs-worker-1 >/dev/null; echo "$(ts) worker SIGKILLed"
mode ok
sleep 3; docker compose start worker >/dev/null 2>&1; echo "$(ts) worker restarted (new consumer name)"
waitfor $id succeeded 90 && sleep 3 && echo "$(ts) job $id: $(status $id)"
echo "PEL after:"; redis XPENDING nq:story:jobs nq-story-workers
curl -s localhost:18000/metrics >/dev/null
docker compose exec -T worker python -c "import urllib.request as u; print('\n'.join(l for l in u.urlopen('http://localhost:9100/metrics').read().decode().splitlines() if l.startswith('nq_story_jobs_claimed')))"

echo; echo "## 4. Provider down: retries with backoff, then DLQ"; mode fail
dead=()
for s in joins aggregates complex_conditions; do
  dead+=($(enq "{\"mode\":\"single\",\"elements\":[\"well_ownership\"],\"skills\":[\"$s\"],\"difficulty\":\"intermediate\"}" | python3 -c 'import sys,json; print(json.load(sys.stdin)["job_id"])'))
done
for id in "${dead[@]}"; do waitfor $id dead 60; echo "$(ts) $id $(status $id)"; done
mode ok
echo; echo "## 5. Poison message straight onto the stream (unknown job id)"
redis XADD nq:story:jobs '*' job_id does-not-exist >/dev/null; sleep 4
echo "DLQ length: $(redis XLEN nq:story:dlq)"
redis XRANGE nq:story:dlq - + | grep -A1 -E '^(job_id|reason|error)$' | grep -v -- -- | paste - - 
echo; echo "## 6. Worker log lines for retries"
docker compose logs worker 2>&1 | grep -E "retry|dead-letter|claim" | tail -15
