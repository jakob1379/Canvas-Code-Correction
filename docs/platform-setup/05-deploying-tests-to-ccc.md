# Deploying Grader Tests to CCC

This guide covers the **current integration contract** between grader assets and
CCC:

- your **Docker image** provides the grading runtime
- your **assets block + assets prefix** point at grader files in S3-compatible storage
- the course block ties those together with Canvas and Prefect settings

## Try It Now

For local development with RustFS:

```bash
$ poe s3
$ poe rustfs-setup
$ printf "%s" "$CANVAS_API_TOKEN" | ccc course setup --no-interactive \
  --token-stdin \
  --course-id 12345 \
  --docker-image ghcr.io/example/cs101-grader:latest
```

Expected result:

```text
✓ Course configuration saved as block: ccc-course-12345-cs101
```

## What CCC Expects

CCC downloads grader assets from the configured bucket block and prefix into
`/workspace/assets`. The default grader command is:

```text
sh /workspace/assets/main.sh
```

That means your assets prefix should contain an executable `main.sh` plus any
supporting files your grader needs.

## Step 1: Build and Publish the Grader Image

Build the grader image from your grader repository:

```bash
$ docker build -t ghcr.io/example/cs101-grader:latest .
```

If workers need to pull the image from a registry, push it:

```bash
$ docker push ghcr.io/example/cs101-grader:latest
```

For authoring guidance, see
[Grader Image Guide](../reference/05-grader-image.md).

## Step 2: Put Assets in S3-Compatible Storage

An assignment gets its tests from one of two places:

- **Its own tests**: you map the assignment with `--work-package`, and setup
  uploads them.
- **Shared tests**: every other assignment uses the course's assets prefix,
  `graders/<course-id>-<slugified-course-code>/`. Setup uploads nothing there.
  After setup (Step 3), upload the files yourself with any S3 client, to the
  bucket that setup prints as `Using assets bucket`.

Shared tests should include at least:

```text
graders/12345-cs101/
  main.sh
  tests/
  fixtures/
```

For local development, `poe rustfs-setup` verifies the RustFS backend. If you
run `ccc course setup` with `--work-package assignment_id:path`, CCC will create
the generated course bucket and assets block for you, then upload each package's
`grader/` or `assets/` directory to `assignments/<assignment id>` in that bucket.

Only that asset directory is uploaded, so a `Dockerfile`, `.git/`, or a local
scratch directory sitting next to it never reaches the bucket. A work-package
root without a `grader/` or `assets/` directory is rejected.

## Step 3: Configure the Course Block

Save the image and generated course settings into the course block:

```bash
$ printf "%s" "$CANVAS_API_TOKEN" | ccc course setup --no-interactive \
  --token-stdin \
  --api-url https://canvas.example.edu \
  --course-id 12345 \
  --docker-image ghcr.io/example/cs101-grader:latest
```

The CLI generates the assets block, assets prefix, and work pool from the
Canvas course and saves them with the course block.

If you also pass `--work-package`, the setup flow uploads the mapped work
packages and persists assignment-specific asset prefixes so runtime downloads
the correct package for each assignment. Uploads are additive first and pruned
afterwards, so a failed upload never empties an assignment's live assets.

## Step 4: Create the Deployment and Start a Worker

```bash
$ ccc system deploy create ccc-course-12345-cs101
$ uv run prefect worker start --pool course-work-pool-12345-cs101
```

The worker host must be able to:

- pull the grader image
- reach the S3-compatible endpoint
- talk to the Prefect API

## Step 5: Run a Dry Test

Run one submission without posting results:

```bash
$ ccc course run 98765 --course ccc-course-12345-cs101 --submission-id 54321 --dry-run
```

That confirms the image, assets, and runtime wiring are correct before you post
grades.

## Troubleshooting

### The grader cannot find `main.sh`

CCC stops before it starts the grader when `main.sh` is missing:

```text
No tests for assignment 98765: main.sh is not in 'graders/12345-cs101/' of assets block ccc-assets-12345-cs101
```

- If the message names the `graders/` prefix, the assignment has no tests of its
  own. Upload shared tests, including `main.sh`, to that prefix.
- To give the assignment its own tests instead, run setup again. Setup stops while
  the course block exists, so delete the block first:

  ```bash
  $ prefect block delete ccc-course-config/ccc-course-12345-cs101
  ```

  Then run `ccc course setup` with all the options you used before, and with
  `--work-package` for every assignment that has its own tests, not only the new
  one. The new block holds only what you pass in that run: settings you changed in
  the old block yourself, such as `grader_command`, go back to their defaults.
- If you used `--work-package`, confirm the package root contains either
  `grader/main.sh` or `assets/main.sh`. A root-level `main.sh` on its own is not
  a valid work package.

### The worker cannot pull the image

- Test `docker pull <image:tag>` on the worker host.
- Add registry credentials if the image is private.

### Asset downloads fail

- Verify the assets block credentials.
- For local RustFS, rerun:

  ```bash
  $ poe rustfs-setup
  ```

## Related Docs

- [Configuring a Course](01-configuring-course.md)
- [Setting Up Prefect](02-setting-up-prefect.md)
- [RustFS Storage](07-rustfs-storage.md)
- [Grader Image Guide](../reference/05-grader-image.md)
