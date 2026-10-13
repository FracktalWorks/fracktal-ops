#!/usr/bin/env python3
"""Production monitoring for Fracktal Quotes, as code (#201).

Creates -- or updates in place, matched by display name -- the Cloud
Monitoring pieces that tell a person when production breaks:

  * an email notification channel (one per --email)
  * uptime checks: backend /health (includes the database), slicer-service
    and dfm /health, and the live site
  * alert policies:
      - a service or the site is down (uptime check failing for 10 min)
      - Cloud Run 5xx errors (any service, sustained)
      - Cloud SQL CPU / memory / disk running out

Safe to re-run: nothing is duplicated, and existing objects are updated to
match this file. Run it after changing anything below, so the live setup
always equals what is reviewed here:

    python scripts/ops/setup_monitoring.py --email ops@example.com [--email ...] [--dry-run]

Auth: uses `gcloud auth print-access-token` (an account with Monitoring
Editor on the project). No dependencies beyond the standard library.

Not covered (yet): the estimator is private, so it has no external uptime
check; its failures surface as backend 5xx/fallbacks. Application errors
with stack traces go to Sentry once SENTRY_DSN is set (apps/backend/main.py).
"""
import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request

PROJECT = "calm-segment-184114"
PROJECT_NUMBER = "317797157742"
REGION = "asia-south1"
SQL_INSTANCE = "fracktal-ops-db"
SQL_TIER = "db-f1-micro"
DB_MEMORY_BYTES = 644_000_000  # db-f1-micro: 0.6 GB (memory/usage reports 644 MB)
PREFIX = "Fracktal: "
API = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}"


def run_host(service: str) -> str:
    return f"{service}-{PROJECT_NUMBER}.{REGION}.run.app"


# (display name, host, path, response must contain)
UPTIME_CHECKS = [
    ("backend", run_host("backend"), "/health", '"database":"connected"'),
    ("slicer-service", run_host("slicer-service"), "/health", '"cura_engine":"available"'),
    ("dfm", run_host("dfm"), "/health", '"status":"ok"'),
    ("website", "fracktal-quotes.appliedadditive.com", "/", "<div id=\"root\">"),
]

CLOUD_RUN_SERVICES = ["backend", "slicer-service", "dfm", "estimator"]

RUNBOOK = (
    "Runbook: docs/GCP-CLOUD-RUN-DEPLOY.md. Roll a service back with "
    "`gcloud run services update-traffic <service> --region asia-south1 --to-revisions <previous>=100` "
    "(each deploy's GitHub Actions summary prints the exact command). "
    "Recent deploys: https://github.com/FracktalWorks/fracktal-ops/actions/workflows/deploy.yml"
)


def token() -> str:
    exe = "gcloud.cmd" if sys.platform == "win32" else "gcloud"
    return subprocess.check_output([exe, "auth", "print-access-token"], text=True).strip()


class Client:
    def __init__(self, dry_run: bool):
        self.dry_run = dry_run
        self._token = token()

    def call(self, method: str, url: str, body=None):
        if self.dry_run and method != "GET":
            print(f"  [dry-run] {method} {url.replace(API, '')}")
            return {"name": "dry-run"}
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Authorization", f"Bearer {self._token}")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {url} -> {e.code}: {e.read().decode()[:800]}")

    def list(self, kind: str, key: str):
        out, page = [], ""
        while True:
            r = self.call("GET", f"{API}/{kind}?pageSize=200" + (f"&pageToken={page}" if page else ""))
            out += r.get(key, [])
            page = r.get("nextPageToken", "")
            if not page:
                return out

    def upsert(self, kind: str, key: str, display: str, body: dict, update_mask: str):
        existing = {o["displayName"]: o for o in self.list(kind, key)}
        body = {**body, "displayName": display}
        if display in existing:
            name = existing[display]["name"]
            print(f"  update  {display}")
            return self.call("PATCH", f"https://monitoring.googleapis.com/v3/{name}?updateMask={update_mask}", body)
        print(f"  create  {display}")
        return self.call("POST", f"{API}/{kind}", body)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--email", action="append", required=True, help="alert recipient (repeatable)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    c = Client(args.dry_run)

    print("Notification channels")
    channels = []
    for email in args.email:
        ch = c.upsert("notificationChannels", "notificationChannels", f"{PREFIX}{email}",
                      {"type": "email", "labels": {"email_address": email}, "enabled": True},
                      "labels,enabled")
        channels.append(ch["name"])

    print("Uptime checks")
    check_ids = {}
    for name, host, path, must_contain in UPTIME_CHECKS:
        body = {
            "monitoredResource": {"type": "uptime_url", "labels": {"project_id": PROJECT, "host": host}},
            "httpCheck": {
                "path": path, "port": 443, "useSsl": True, "validateSsl": True, "requestMethod": "GET",
                "acceptedResponseStatusCodes": [{"statusClass": "STATUS_CLASS_2XX"}],
            },
            "contentMatchers": [{"content": must_contain, "matcher": "CONTAINS_STRING"}],
            "period": "300s",
            "timeout": "30s",
            # 3 regions is the minimum; every 5 min keeps this well inside
            # the free uptime-check allowance and adds no meaningful load.
            "selectedRegions": ["ASIA_PACIFIC", "EUROPE", "USA_OREGON"],
        }
        uc = c.upsert("uptimeCheckConfigs", "uptimeCheckConfigs", f"{PREFIX}{name} uptime", body,
                      "httpCheck,contentMatchers,period,timeout,selectedRegions")
        check_ids[name] = uc["name"].split("/")[-1]

    print("Alert policies")

    def policy(display, conditions, doc):
        c.upsert("alertPolicies", "alertPolicies", f"{PREFIX}{display}", {
            "combiner": "OR",
            "conditions": conditions,
            "notificationChannels": channels,
            "enabled": True,
            "alertStrategy": {"autoClose": "1800s"},
            "documentation": {"content": f"{doc}\n\n{RUNBOOK}", "mimeType": "text/markdown"},
        }, "conditions,notificationChannels,enabled,alertStrategy,documentation,combiner")

    for name, host, path, _ in UPTIME_CHECKS:
        policy(f"{name} is down", [{
            "displayName": f"{name} uptime check failing",
            "conditionThreshold": {
                "filter": ('metric.type="monitoring.googleapis.com/uptime_check/check_passed" '
                           f'AND metric.label.check_id="{check_ids[name]}" AND resource.type="uptime_url"'),
                "aggregations": [{
                    "alignmentPeriod": "1200s", "perSeriesAligner": "ALIGN_NEXT_OLDER",
                    "crossSeriesReducer": "REDUCE_COUNT_FALSE", "groupByFields": ["resource.label.*"],
                }],
                "comparison": "COMPARISON_GT", "thresholdValue": 1, "duration": "600s",
                "trigger": {"count": 1},
            },
        }], f"https://{host}{path} has failed from more than one region for 10 minutes.")

    services = ", ".join(f'"{s}"' for s in CLOUD_RUN_SERVICES)
    policy("Cloud Run 5xx errors", [{
        "displayName": "5xx responses above 3/min for 5 min",
        "conditionThreshold": {
            "filter": ('resource.type="cloud_run_revision" AND metric.type="run.googleapis.com/request_count" '
                       'AND metric.label.response_code_class="5xx" '
                       f'AND resource.label.service_name=one_of({services})'),
            "aggregations": [{
                "alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_RATE",
                "crossSeriesReducer": "REDUCE_SUM", "groupByFields": ["resource.label.service_name"],
            }],
            "comparison": "COMPARISON_GT", "thresholdValue": 0.05, "duration": "300s",
            "trigger": {"count": 1},
        },
    }], "A Cloud Run service is returning server errors (5xx) at more than ~3 per minute. "
        "Check that service's logs; a deploy in the last hour is the usual cause.")

    policy("retention cleanup job failures", [
        {
            "displayName": "Job failed",
            "conditionThreshold": {
                "filter": ('resource.type="cloud_run_job" AND metric.type="run.googleapis.com/job/completed_execution_count" '
                           'AND metric.label.result="failed" AND resource.label.job_name="retention-cleanup"'),
                "aggregations": [{
                    "alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_SUM",
                    "crossSeriesReducer": "REDUCE_SUM"
                }],
                "comparison": "COMPARISON_GT", "thresholdValue": 0, "duration": "0s",
                "trigger": {"count": 1},
            }
        },
        {
            "displayName": "Job hasn't succeeded in 48h",
            "conditionAbsent": {
                "filter": ('resource.type="cloud_run_job" AND metric.type="run.googleapis.com/job/completed_execution_count" '
                           'AND metric.label.result="succeeded" AND resource.label.job_name="retention-cleanup"'),
                "aggregations": [{
                    "alignmentPeriod": "86400s", "perSeriesAligner": "ALIGN_SUM",
                    "crossSeriesReducer": "REDUCE_SUM"
                }],
                "duration": "172800s",
                "trigger": {"count": 1},
            }
        }
    ], "The retention cleanup job failed, or hasn't successfully completed in the last 48 hours. This risks database/storage drift and missing the GCS lifecycle window.")

    def sql(metric, limit, what, label=None):
        return {
            "displayName": f"Cloud SQL {what} above {label or f'{int(limit * 100)}%'} for 10 min",
            "conditionThreshold": {
                "filter": (f'resource.type="cloudsql_database" AND metric.type="cloudsql.googleapis.com/database/{metric}" '
                           f'AND resource.label.database_id="{PROJECT}:{SQL_INSTANCE}"'),
                "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_MEAN"}],
                "comparison": "COMPARISON_GT", "thresholdValue": limit, "duration": "600s",
                "trigger": {"count": 1},
            },
        }

    policy("database resources", [
        sql("cpu/utilization", 0.9, "CPU"),
        # NOT memory/utilization: on a shared-core tier (db-f1-micro) Cloud SQL
        # reports it pinned at 1.0 (and memory/usage at the full 644 MB) no
        # matter the load -- it fired the moment this policy was created
        # (2026-10-06) while real use was ~150 MB. memory/total_usage is the
        # real figure; alert at 85% of the tier's 644 MB. Re-set if the tier
        # changes.
        sql("memory/total_usage", 0.85 * DB_MEMORY_BYTES, "memory used",
            label=f"{int(0.85 * DB_MEMORY_BYTES / 1e6)} MB (85% of {SQL_TIER})"),
        sql("disk/utilization", 0.85, "disk"),
    ], f"The production database ({SQL_INSTANCE}, db-f1-micro) is running out of CPU, memory or disk. "
       "Disk: storage auto-increase should be on; CPU/memory: consider a larger tier.")

    print("Done." if not args.dry_run else "Dry run: nothing changed.")


if __name__ == "__main__":
    main()
