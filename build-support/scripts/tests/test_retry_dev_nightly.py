import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import retry_dev_nightly as nightly


class RetryDevNightlyTest(unittest.TestCase):
    def setUp(self):
        self.job = {
            "id": 21,
            "conclusion": "cancelled",
            "runner_name": "",
            "steps": [],
            "check_run_url": "https://api.github.com/repos/org/repo/check-runs/31",
        }
        self.jobs = [self.job, {"conclusion": "success"}]
        self.annotations = [{"annotation_level": "failure", "message": nightly.HOSTED_FAILURE}]
        self.current = {"run_attempt": 1, "conclusion": "failure"}

    def endpoint(self):
        responses = {
            "repos/org/repo/actions/runs/10/attempts/1/jobs?per_page=100": {
                "total_count": len(self.jobs), "jobs": self.jobs,
            },
            "repos/org/repo/check-runs/31/annotations": self.annotations,
            "repos/org/repo/actions/runs/10": self.current,
        }
        with patch.object(nightly, "read_api", side_effect=responses.__getitem__):
            return nightly.retry_endpoint("org/repo", 10)

    def test_only_unallocated_job_is_retried(self):
        self.assertEqual("repos/org/repo/actions/jobs/21/rerun", self.endpoint())

    def test_multiple_allocation_failures_share_one_retry(self):
        self.jobs.append(dict(self.job, id=22, conclusion="failure"))
        self.assertEqual("repos/org/repo/actions/runs/10/rerun-failed-jobs", self.endpoint())

    def test_mixed_test_failure_blocks_retry(self):
        self.jobs.append(dict(self.job, conclusion="failure", steps=[{"conclusion": "failure"}]))
        self.assertIsNone(self.endpoint())

    def test_capacity_notice_alone_cannot_retry_cancellation(self):
        self.annotations = [{"annotation_level": "notice", "message": "Capacity constraints"}]
        self.assertIsNone(self.endpoint())

    def test_assigned_runner_blocks_retry(self):
        self.job["runner_name"] = "GitHub Actions 1"
        self.assertIsNone(self.endpoint())

    def test_stale_event_after_manual_retry_is_ignored(self):
        self.current["run_attempt"] = 2
        self.assertIsNone(self.endpoint())
