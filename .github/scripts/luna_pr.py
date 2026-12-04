"""Read a selection from main. Never extract or execute artifact contents."""

import hashlib
import io
import json
import os
import subprocess
import time
import zipfile


def api(path):
    return subprocess.check_output(
        ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"], timeout=15
    )


def read_selection(artifact, expected):
    # Artifact names are caller-controlled. Bind the immutable ID to a successful
    # main workflow_run from this repo before reading data from it.
    run_id = artifact["workflow_run"]["id"]
    run = json.loads(api(f"actions/runs/{run_id}"))
    repo = int(os.environ["GITHUB_REPOSITORY_ID"])
    # A stacked PR's diff base can be a feature branch. Its producer must
    # still be on main. If main moved, prefer defaults to an older producer.
    trusted_sha = expected["base"]
    if expected["base_ref"] != "main":
        trusted_sha = json.loads(api("git/ref/heads/main"))["object"]["sha"]
    if (run["path"] != ".github/workflows/luna.yml" or run["event"] != "workflow_run"
            or run["head_branch"] != "main" or run["head_sha"] != trusted_sha
            or run["head_repository"]["id"] != repo or run["repository"]["id"] != repo):
        raise ValueError("unexpected producer")
    if run["status"] != "completed":
        return None
    if run["conclusion"] != "success" or artifact["size_in_bytes"] > 65536:
        raise ValueError("unusable selection")
    archive = api(f"actions/artifacts/{artifact['id']}/zip")
    if artifact["digest"] != "sha256:" + hashlib.sha256(archive).hexdigest():
        raise ValueError("artifact digest mismatch")
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        if z.namelist() != ["selection.json"] or z.getinfo("selection.json").file_size > 65536:
            raise ValueError("unexpected archive")
        envelope = json.loads(z.read("selection.json"))
    plan = envelope.pop("plan")
    if envelope != expected or not isinstance(plan, dict):
        raise ValueError("selection does not match this PR run")
    # One line only. The repo's existing planner validates suite and test IDs.
    return json.dumps(plan, separators=(",", ":"), ensure_ascii=True)


def main():
    env = os.environ
    with open(env["GITHUB_EVENT_PATH"]) as f:
        pr = json.load(f)["pull_request"]
    expected = dict(run=int(env["GITHUB_RUN_ID"]), pr=pr["number"],
                    head=pr["head"]["sha"], base=pr["base"]["sha"], base_ref=pr["base"]["ref"])
    name = f"luna-pr-{expected['run']}"
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        page = json.loads(api(f"actions/artifacts?name={name}"))
        if page["total_count"]:
            if page["total_count"] != 1 or page["artifacts"][0]["name"] != name:
                raise ValueError("ambiguous selection")
            plan = read_selection(page["artifacts"][0], expected)
            if plan and len(plan) <= 65536:
                with open(env["GITHUB_OUTPUT"], "a") as f:
                    print(f"plan={plan}", file=f)
                return
        # Re-running CI does not emit another workflow_run.requested event.
        if int(env["GITHUB_RUN_ATTEMPT"]) > 1:
            break
        time.sleep(10)
    print("No timely selection from main. Using the default suites.")


if __name__ == "__main__":
    main()
