- `autouse=True` is a deadly sin that produces unwanted sideeffects, never use that.

## Test helpers

- Share a helper or fixture instead of copying a setup block. The required
  SonarCloud check fails when more than 3% of the new lines are duplicated, and it
  counts `tests/`.

## Running flows without services

- `correct_submission_flow` runs without a Prefect server, RustFS or Docker: use the
  `prefect_testing_environment` fixture and patch `prepare_workspace_task` and
  `execute_grader` in `canvas_code_correction.flows.correction`.
- To fake Canvas over HTTP, patch `requests.adapters.HTTPAdapter.send`. Prefect uses
  `httpx`, so its own calls still work.
- Put the body of a hand-built `requests.Response` in `raw`
  (`response.raw = io.BytesIO(body)`). With only `_content` set, `iter_content`
  silently returns nothing.
- Prefect's test server tries to reach `sens-o-matic.prefect.io` for telemetry.
  Tests pass when a sandbox or proxy blocks it.
