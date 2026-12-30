# Development Roadmap

## Current Status

Canvas Code Correction has completed its v2 rewrite from a legacy bash-based
system to a modern Prefect-based architecture. **All planned milestones are now
complete** and the codebase has moved into ongoing maintenance and incremental
improvement.

You can:

- **Deploy the system** using the
  [platform setup guide](../platform-setup/01-configuring-course.md)
- **Explore the architecture** in the
  [architecture reference](../reference/01-architecture.md)
- **Follow the migration plan** for legacy users in
  [Phase 2 migration](./02-phase-2-migration-plan.md)

The table below shows the completed milestones and their current state.

## Milestones

| Milestone                             | Status      | Key Deliverables                                                                                          | Notes                                                                                                       |
| ------------------------------------- | ----------- | --------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| **Phase 1 – Bootstrap**               | ✅ Complete | Core scaffolding, uv‑managed dependencies, Prefect flow skeleton                                          | Establishes the modern Python foundation                                                                    |
| **Phase 1.5 – Test/Dev Environment**  | ✅ Complete | Shared Canvas cloud course (`https://canvas.instructure.com/courses/13121974`) for validation             | Enables rapid iteration without affecting production courses                                                |
| **Phase 2 – Canvas Client Migration** | ✅ Complete | Canvas client, workspace store, Docker runner, result collector, uploader tasks, end‑to‑end Prefect flow  | All components implemented and tested; see the [migration plan](./02-phase-2-migration-plan.md) for details |
| **Phase 3 – Container Runner**        | ✅ Complete | Docker execution with resource limits, smoke tests                                                        | Runner hardened for security and resource isolation                                                         |
| **Phase 4 – Webhooks & Queueing**     | 🟡 Core complete | FastAPI receiver, Canvas signed-payload validation, rate limiting, duplicate suppression, and Prefect deployments | Local tunnel workflow is available; production operations and any external queue remain separate work |
| **Phase 5 – Reporting & Docs**        | ✅ Complete | Automated run summaries, expanded MkDocs content, GitHub Actions CI                                       | Documentation and reporting fully integrated into the CI/CD pipeline                                        |

## What’s Next

With the v2 rewrite complete, the project now enters a **maintenance and
enhancement phase**. Future work will focus on:

- **Performance optimizations** – profiling and improving execution latency
- **Extended grader language support** – adding runtimes for additional
  programming languages
- **Enhanced monitoring** – deeper integration with Prefect Cloud and custom
  dashboards
- **Community contributions** – streamlining the contributor workflow and
  expanding the example gallery

If you have ideas or need a specific feature, please open an issue on the
project repository.

## Contributing

Contributions target the `main` branch via focused pull requests. **Every change
must be accompanied by updated documentation** in this site.

Before you start:

1. **Read the
   [contributing guidelines](https://github.com/jakob1379/Canvas-Code-Correction/blob/main/CONTRIBUTING.md)**
   and the [architecture overview](../reference/01-architecture.md).
2. **Discuss larger changes** by opening an issue first.
3. **Follow the [Conventional Commits](https://www.conventionalcommits.org/)
   standard** for commit messages.
4. **Run the test suite** with `pytest` and ensure all checks pass.
5. **Update the relevant documentation** (tutorials, references, or this
   roadmap) to reflect your changes.

For small fixes (typos, broken links) you can submit a PR directly.

!!! note
    The project uses simple feature branching. Start a new feature with
    `git switch -c feat/<feature-name> main` and create a pull request against
    `main`. Follow conventional commit naming (feat/, fix/, docs/, etc.) for branch
    names.
