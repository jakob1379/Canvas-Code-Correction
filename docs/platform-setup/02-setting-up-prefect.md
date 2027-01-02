# Setting Up Prefect

CCC stores course blocks in **Prefect**, creates webhook-oriented deployments
through **`ccc system deploy create`**, and executes those deployments with
**workers** attached to a work pool.

## Try It Now

For a course block named `ccc-course-12345-cs101`, this is the shortest local setup:

```bash
$ poe prefect
```

In a second terminal:

```bash
$ uv run prefect work-pool create --type process course-work-pool-12345-cs101
$ ccc system deploy create ccc-course-12345-cs101
$ ccc system worker start --course ccc-course-12345-cs101
```

Expected deployment output includes:

```text
Creating deployment for course block: ccc-course-12345-cs101
Deployment 'ccc-cs101-deployment' created/updated successfully
```

## Step 1: Start the Prefect API

For local development, run:

```bash
$ poe prefect
```

This starts the Prefect UI and API at `http://localhost:4200`.

If you use a remote Prefect environment, set `PREFECT_API_URL` and
`PREFECT_API_KEY` accordingly before running CCC commands.

## Step 2: Create the Work Pool

The course block stores a `work_pool_name`. Create that pool before starting a
worker.

```bash
$ uv run prefect work-pool create --type process course-work-pool-12345-cs101
```

You only need to do this once per pool name.

## Step 3: Create the Deployment

CCC owns the deployment shape for webhook-triggered corrections. Do not build
it manually with `prefect deployment build`; use the CLI wrapper instead.

```bash
$ ccc system deploy create ccc-course-12345-cs101
```

The default deployment name for that block is:

```text
webhook-correction-flow/ccc-cs101-deployment
```

If you set a custom deployment name in the course block, CCC will use that
instead.

## Step 4: Start a Worker

Start a worker subscribed to the same pool as the course block:

```bash
$ ccc system worker start --course ccc-course-12345-cs101
```

Expected output begins with:

```text
Starting Prefect worker for pool: course-work-pool-12345-cs101
```

For a `shared_environment` course that has `RUSTFS_*` credentials in the
environment, this line appears first:

```text
Mirrored RUSTFS_* credentials into AWS_* for the worker
```

The worker host must have:

- Docker access
- Network access to the Prefect API
- Any registry credentials needed to pull the grader image

## Step 5: Verify the Stack

Run the local health check:

```bash
$ ccc system status
```

Expected output contains health lines for:

- `Prefect server`
- `RustFS (S3)` when credentials are configured

Then trigger a small manual run:

```bash
$ ccc course run 98765 --course ccc-course-12345-cs101 --submission-id 54321 --dry-run
```

That verifies the course block loads and the flow can execute without posting
results.

## Limit Parallel Runs

By default, a worker starts every waiting webhook run at once. Set a
**concurrency limit** in Prefect to protect the worker host or a slow grader.

To limit the whole course, set the limit on its **work pool**:

```bash
$ uv run prefect work-pool set-concurrency-limit course-work-pool-12345-cs101 4
```

Expected output:

```text
Set concurrency limit for work pool 'course-work-pool-12345-cs101' to 4
```

CCC puts each webhook run in a **work queue** named `assignment-<assignment-id>`,
so you can also limit one assignment. Before its first run, create the queue with
a limit:

```bash
$ uv run prefect work-queue create assignment-98765 --pool course-work-pool-12345-cs101 --limit 1
```

Prefect creates the queue on the assignment's first run. After that, change the
limit on the existing queue:

```bash
$ uv run prefect work-queue set-concurrency-limit assignment-98765 1 --pool course-work-pool-12345-cs101
```

At the course limit, Prefect starts waiting runs by queue priority, not by age: the
queue with the lowest priority number goes first. A new queue gets the first free
number, so an assignment whose queue was created earlier usually goes first.

Runs over a limit wait until an earlier run finishes. To see them, follow
[Monitoring Results](04-monitoring-results.md#see-waiting-and-active-runs).

These limits cover webhook runs only. `ccc course run` grades one submission at a
time and does not use the work pool.

## Troubleshooting

### The deployment command fails

- Confirm `PREFECT_API_URL` points at a reachable Prefect API.
- Confirm the course block exists with `ccc course list`.

### The worker stays idle

- Confirm the worker pool name matches the course block.
- Confirm you started the worker with `ccc system worker start --course ...` for
  the same course block.
- Inspect the deployment in Prefect:

  ```bash
  $ uv run prefect deployment inspect webhook-correction-flow/ccc-cs101-deployment
  ```

### The worker cannot pull the grader image

- Test Docker locally with `docker pull <image>`.
- Add registry credentials to the worker environment if the image is private.

## Next Steps

- [Scheduling Corrections](03-scheduling-corrections.md)
- [Monitoring Results](04-monitoring-results.md)
- [Running Prefect Locally](06-prefect-agent.md)
