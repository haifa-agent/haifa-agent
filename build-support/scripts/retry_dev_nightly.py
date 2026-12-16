"""Retry a failed Dev Nightly run only when hosted runners never picked up the jobs."""

import json
import os
import subprocess


HOSTED_FAILURE = "The job was not acquired by Runner of type hosted even after multiple attempts"


def read_api(path):
    return json.loads(subprocess.check_output(["gh", "api", path]))


def retry_endpoint(repo, run_id):
    run_path = f"repos/{repo}/actions/runs/{run_id}"
    result = read_api(f"{run_path}/attempts/1/jobs?per_page=100")
    jobs = result["jobs"]
    if len(jobs) != result["total_count"]:
        return None

    failed = [job for job in jobs if job["conclusion"] != "success"]
    if not failed:
        return None
    for job in failed:
        if job["conclusion"] not in ("cancelled", "failure") or job["runner_name"] or job["steps"]:
            return None
        check_id = job["check_run_url"].rsplit("/", 1)[-1]
        annotations = read_api(f"repos/{repo}/check-runs/{check_id}/annotations")
        if not any(
            item["annotation_level"] == "failure" and item["message"] == HOSTED_FAILURE
            for item in annotations
        ):
            return None

    # A manual retry or a repeated workflow_run delivery can make the event stale.
    current = read_api(run_path)
    if current["run_attempt"] != 1 or current["conclusion"] != "failure":
        return None
    if len(failed) == 1:
        return f"repos/{repo}/actions/jobs/{failed[0]['id']}/rerun"
    return f"{run_path}/rerun-failed-jobs"


if __name__ == "__main__":
    endpoint = retry_endpoint(os.environ["GITHUB_REPOSITORY"], os.environ["NIGHTLY_RUN_ID"])
    if endpoint:
        subprocess.run(["gh", "api", "--method", "POST", endpoint], check=True)
        print(f"Requested one retry via {endpoint}")
    else:
        print("No eligible runner allocation failure to retry.")
