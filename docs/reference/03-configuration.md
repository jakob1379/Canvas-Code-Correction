# Configuration Reference

CCC loads runtime configuration from **Prefect course blocks** and a small set
of environment variables.

## Try It Now

Create a course block:

```bash
$ printf "%s" "$CANVAS_API_TOKEN" | ccc course setup --no-interactive \
  --token-stdin \
  --api-url https://canvas.example.edu \
  --course-id 12345 \
  --docker-image ghcr.io/example/cs101-grader:latest
```

Verify it:

```bash
$ ccc course list
```

## Runtime Loading Path

CCC turns a `ccc-course-<canvas-course-id>-<slugified-course-code>` block into runtime settings with:

- `canvas_code_correction.bootstrap.load_course_block`
- `canvas_code_correction.bootstrap.load_settings_from_course_block`

The runtime model itself lives in `src/canvas_code_correction/config.py`.

## Runtime Settings Model

### Canvas

- `api_url`
- `token`
- `course_id`

### Assets

- `bucket_block`
- `path_prefix`
- `assignment_path_prefixes`
- `storage_auth_mode`

`storage_auth_mode` is `shared_environment` for courses created by
`ccc course setup`, meaning the runtime reads its S3 credentials from the
ambient `RUSTFS_*` environment. Course blocks created before this setting
existed default to `embedded_block_credentials` and keep using the credentials
stored on their assets block.

### Grader

- `docker_image`
- `work_pool_name`
- `env`
- `command`
- `timeout_seconds`
- `memory_mb`
- `upload_check_duplicates`
- `upload_comments`
- `upload_grades`
- `upload_verbose`

### Workspace

- `root`

### Webhook

- `secret`
- `deployment_name`
- `enabled`
- `auth_mode`
- `canvas_jwks_url`
- `require_jwt`
- `rate_limit`
- `allow_canvas_api_fallback`

`canvas-api` authentication only checks that the submission exists in Canvas,
so it takes effect only when `allow_canvas_api_fallback` is also true.
`ccc course setup --webhook-auth canvas-api` sets both. The secret-based
`hmac` and `legacy-bearer-jwt` modes remain for existing blocks; setup does not
offer them because it cannot store a webhook secret.

New course blocks use `canvas-signed-jwt`, which verifies the compact Canvas
Live Events request body using Canvas-managed JWKs. `require_jwt` and the local
webhook secret describe legacy bearer-JWT/HMAC clients; they are not the Canvas
Live Events **Sign Payload** mechanism.

## Persisted Course Block Fields

The `CourseConfigBlock` in
`src/canvas_code_correction/prefect_blocks/canvas.py` persists these important
fields:

- `canvas_api_url`
- `canvas_token`
- `canvas_course_id`
- `asset_bucket_block`
- `asset_path_prefix`
- `assignment_asset_prefixes`
- `storage_auth_mode`
- `grader_image`
- `work_pool_name`
- `grader_env`
- webhook fields such as `deployment_name`, `webhook_enabled`,
  `webhook_auth_mode`, `webhook_canvas_jwks_url`, and `webhook_rate_limit`

## CLI-to-Block Mapping

`ccc course setup` populates these key fields:

| Input source | Stored field |
| --- | --- |
| `--api-url` | `canvas_api_url` |
| `--course-id` | `canvas_course_id` |
| `--docker-image` | `grader_image` |
| `--env` | `grader_env` |
| `--webhook-auth` | `webhook_auth_mode` |
| `--webhook-jwks-url` | `webhook_canvas_jwks_url` |
| `--webhook-rate-limit` | `webhook_rate_limit` |
| `--webhook-disabled` | `webhook_enabled=false` |
| `--webhook-auth canvas-api` | `webhook_allow_canvas_api_fallback=true` |
| generated course ID and slugified course code | `asset_bucket_block` |
| generated course ID and slugified course code | `asset_path_prefix` |
| generated shared-environment setup | `storage_auth_mode=shared_environment` |
| generated course ID and slugified course code | `work_pool_name` |
| `--work-package` | `assignment_asset_prefixes` |

Each `--work-package assignment_id:path` mapping uploads that package's
`grader/` or `assets/` directory to `assignments/<assignment id>` in the course
bucket, and records the prefix in `assignment_asset_prefixes`. Assignments
without a mapping fall back to `asset_path_prefix`, the place for tests that
several assignments share. Setup saves this prefix but uploads nothing there, so
[upload shared tests yourself](../platform-setup/05-deploying-tests-to-ccc.md#step-2-put-assets-in-s3-compatible-storage)
after setup.

Before the grader starts, CCC checks that each file `grader_command` names in
`/workspace/assets` was downloaded. If one is missing, the run fails with
`No tests for assignment ...`. The check covers arguments that are a plain path,
such as `/workspace/assets/main.sh`. It skips everything else, such as shell
strings (`sh -c "/workspace/assets/main.sh --strict"`), globs, pytest node IDs,
paths with spaces, and `/workspace/assets` itself.

## Environment Variables

### Prefect

| Variable | Purpose | Example |
| --- | --- | --- |
| `PREFECT_API_URL` | Prefect API endpoint | `http://localhost:4200/api` |
| `PREFECT_API_KEY` | Prefect API key when required | `pnu_...` |

### Canvas and tests

| Variable | Purpose | Example |
| --- | --- | --- |
| `CANVAS_API_URL` | Canvas base URL | `https://canvas.instructure.com` |
| `CANVAS_API_TOKEN` | Canvas API token | `7~...` |
| `CANVAS_COURSE_ID` | Test or local course ID | `12345` |
| `CANVAS_TEST_ASSIGNMENT_ID` | Integration-test assignment ID | `59160606` |

### Workspace

| Variable | Purpose | Example |
| --- | --- | --- |
| `CCC_WORKSPACE_ROOT` | Override workspace root | `/tmp/ccc/workspaces` |

### Local Live Events stack

| Variable | Purpose |
| --- | --- |
| `CLOUDFLARE_TUNNEL_TOKEN` | Secret token for a remotely managed named tunnel |
| `CCC_WEBHOOK_PUBLIC_URL` | Stable public HTTPS origin, without a trailing slash |
| `CCC_COURSE_SLUG` | Generated `<course id>-<slugified course code>` slug; selects `ccc-course-<slug>` and `course-work-pool-<slug>` |
| `CANVAS_LIVE_EVENTS_JWKS_URL` | Optional Canvas signing-key endpoint override |
| `CCC_WEBHOOK_DRY_RUN` | Keep Canvas writes disabled; defaults to `true` |

### RustFS / S3-compatible storage

| Variable | Default | Purpose |
| --- | --- | --- |
| `RUSTFS_ENDPOINT` | `http://localhost:9000` | S3 endpoint |
| `RUSTFS_ACCESS_KEY` | `rustfsadmin` | Shared S3 access key |
| `RUSTFS_SECRET_KEY` | `rustfsadmin` | Shared S3 secret key |
| `RUSTFS_BUCKET_NAME` | `test-assets` | Bucket name |
| `RUSTFS_PREFIX` | `dev` | Prefix used by `poe rustfs-setup` |

See [Testing Canvas Live Events Locally](../platform-setup/08-local-live-events.md)
for the complete `.env.dev`, tunnel, Canvas Data Services, and dry-run workflow.

For shared-environment course setup, CCC uses `RUSTFS_ACCESS_KEY` and
`RUSTFS_SECRET_KEY` for both setup-time uploads and runtime downloads.

## Common Errors

Missing token:

```bash
$ ccc course setup --no-interactive
```

Expected output:

```text
--token or --token-stdin is required in non-interactive mode
```

Invalid Canvas credentials:

```bash
$ ccc course setup --no-interactive --token invalid --course-id 12345
```

Expected output begins with:

```text
Error: Failed to validate Canvas credentials
```

## Related Docs

- [CLI Reference](02-cli.md)
- [Configuring a Course](../platform-setup/01-configuring-course.md)
- [RustFS Storage](../platform-setup/07-rustfs-storage.md)
