# MTW-MeSH - agent contributor instructions

## Purpose and document hierarchy

This file defines how contributors and coding agents change this repository. It is
the top-level project instruction file. The files in `specs` define the product
and its approved implementation constraints.

Use this top-down authority structure:

1. `AGENTS.md` defines the change process, repository policy, and quality rules.
2. `specs/PROJECT.md` is the source of truth for development and operations.
3. `README.md` provides developer-facing instructions for installing, testing,
   building the project.
4. `docs/*.md` provides user-facing installation and operational instructions.

When writing the installation documentation - do not describe what a command does internally.
Public info shall go into the cli.md reference and the internals into the PROJECT.md
Do not reference PROJECT.md from the user-facing docs.

A specialized specification can add detail within its ownership boundary. It
must not override a higher-level document or a sibling specification. Report a
conflict before making a material change.

## Repository documentation and wiki boundaries

- The wiki https://github.com/filak/MTW-MeSH/wiki/ owns project concepts, the public RDF translation model, data sources,
  dataset selection, translation and approval workflows, the annual MeSH lifecycle,
  and publication workflows such as SKOS. Explain purposes, inputs, outputs,
  decisions, and editorial validation checkpoints there.
- Repository documentation owns version-specific installation, configuration,
  service management, reverse proxy setup, upgrades, backup, restore,
  troubleshooting, and executable operational procedures.
- `README.md` owns developer setup and checks. It also provides clear entry links
  to the operational documentation and the conceptual wiki.
- `docs/cli.md` owns the management CLI reference, including options, configuration
  resolution, supported inputs, limitations, and exit codes. It also owns the
  `mtw tools` reference, including purposes, inputs, outputs, arguments, examples,
  and limitations. Task guides in `docs/` own complete operational procedures.
- `docs/sparql/README.md` explains the example queries and their relationship to
  production templates.
- `specs/PROJECT.md` owns internal architecture and implementation constraints.
  Do not make it a prerequisite for wiki readers or operators.

Wiki workflows may use tools from this codebase. Explain why and when to use a
tool in the wiki, and link to its maintained repository reference for syntax and
execution. Keep annual-update concepts and editorial review in the wiki; keep
environment-specific update commands and recovery procedures in repository docs.
Link to external repositories for procedures owned by those projects.

Give each procedure or reference one authoritative home. Cross-link instead of
duplicating instructions. A short command example in the wiki is acceptable when
it explains a workflow, but it must link to the maintained reference.
Do not tell user what not to do - just tell him what to do with clear examples.

When replacing an operational wiki page, preserve its URL as a short pointer to
the relevant repository guide. Complete and review the destination for 1.8.0
before replacing the wiki instructions. Review legacy commands before transferring
them; do not copy old paths, ports, initialization, or storage deletion steps
without checking the current implementation. Identify the applicable version in
operational links and use a matching branch or tag when version-specific.

## General rules

- Use only technologies approved by the specification that owns the affected
  component.
- Do not replace or extend the approved stack without explicit user approval.
- Do not add a production dependency without explicit user approval.
- Prefer a simple design to an unnecessary abstraction.
- Record durable architectural decisions in project documentation, not only in chat history.

## Command execution

- Use the project virtual environment for all repository Python commands.
  Select `.venv` first, then `venv` if `.venv` does not exist.
- Invoke the selected interpreter by its explicit path. On Windows, use
  `.\.venv\Scripts\python.exe`; on Linux, use `.venv/bin/python`.
  Substitute `venv` when that is the selected environment.
- Before the first Python command in a session, verify the selected interpreter
  with `-c "import sys; print(sys.executable); print(sys.version)"`.
- Run Python tools and dependency commands through that interpreter with
  `-m black`, `-m flake8`, `-m pytest`, `-m djlint`, or `-m pip` as applicable.
- If the environment or a required tool is unavailable, report the exact
  environment checked. Do not fall back to system Python or infer that a tool
  is missing from the project because it is missing from another interpreter.
- Execute each verification command as a separate tool invocation.
- Avoid combining tests, linting, Git inspection, and searches into one
  PowerShell script.
- Avoid explicit nested `pwsh.exe -Command` wrappers where the execution
  tool can run the command directly.
- Use the tool's working-directory parameter instead of prepending `cd`.
- Use `rg` for searches and `Get-Content` for reading files.
- Do not modify Codex rule files unless explicitly requested.
- When approval is needed, prefer an existing reusable command prefix
  over proposing approval for a whole script.

## Agent resource and token discipline

This section limits token usage and tool execution.

### Context minimization

- Read at most 5 files before acting. Read more only when the task requires it.
- Do not run `rg` without a path filter for initial exploration. Use `specs/PROJECT.md` and this file for project structure.
- Do not read build output, `venv/`, `dist/`.
- Do not re-read a file already read in this session.

### Execution limits

- Keep tool calls small and focused. Do not combine verification, linting, and Git inspection in one call.
- Limit exploration to 15 tool invocations. If the task is not clear after 15 invocations, stop and report findings.
- Run only relevant tests: `pytest tests/unit/<affected_module>`. Do not run full test suite unless the task requires it.
- Run one verification command per invocation: Black, then Flake8, then pytest. Do not batch them.
- If a command fails twice with the same error, stop and report. Do not loop.

### Chat efficiency

- Use Ask mode before Agent mode. Escalate to Agent mode only when Ask mode cannot complete the task.
- Start a new chat for a new task. Do not reuse long chat history.
- Prefer `#file` or file path reference to `@workspace`.
- Autocomplete is disabled by user preference. Do not attempt to enable inline suggestions. Act only when invoked via chat or explicit command.

## Dependency management

- Use `pip` directly for normal project dependency management.
- Maintain `requirements_mtw.txt` unless deployment requires it.
- Maintain `requirements_dev.txt` for project development dependencies.

## Runtime and deployment context

- Use Python 3.12.
- Support Microsoft Windows for development.
- Support Microsoft Windows Server for native production deployment.
- Support Docker deployment with Docker Desktop and Linus Docker.
- Preserve the separate app and worker processes in both deployment environments.

## Logging context

- Use the Python standard `logging` package.
- Write operational logs to standard output and standard error.
- Let container infrastructure collect standard output and standard error.
- Include timestamps, severity, and process names.
- Include request or job correlation identifiers when available.
- Do not log credentials, session identifiers, uploaded document contents, or
  complete LLM payloads.

Console logging is always available. Debug mode can
add a separate debug log. Log records include component, client address, and
correlation identifier fields when available.

## Python conventions and quality checks

- Format Python with Black.
- Check Python with Flake8.
- Use `pytest` for automated testing.
- Add type annotations to new public functions.
- Prefer `isinstance(value, ExpectedType)` for type checks.
  When replacing a `type()` check, preserve validation requirements, including
  rejection of `bool` values where an integer is required.
- Prefer `pathlib.Path` to `os.path`.
- Use application factories where practical.
- Keep route handlers small.
- Put business logic in service modules.
- Keep database access outside templates and presentation code.
- Preserve the background-processing boundary in `specs/PROJECT.md`.
- Use `tests/unit` for tests without external services.
- Use `tests/conftest.py` for shared pytest fixtures.

## Security rules

- Apply component-specific security requirements from the applicable
  specification.
- Never commit or disclose a secret.

## Technical writing

Use Simplified Technical English style for documentation, interface text, and operating instructions.

- Use short, direct sentences.
- Use active voice where possible.
- Give one instruction in each sentence.
- Give one topic in each paragraph.
- Use the same term for the same concept.
- Avoid idioms, slang, metaphors, and ambiguous pronouns.
- Put conditions before actions.
- Preserve exact identifiers, commands, API names, and error messages.
- Describe text as `STE-style` unless formal ASD-STE100 compliance was verified.

## Agent response style

- Keep final reports under 10 lines, except for the code reviews.
- List changed files, verification result, and important decisions.
- Do not paste full file contents. Refer to file path and line number.
- Do not repeat product scope or configuration that is already in `specs/`.
- Preserve exact identifiers and commands.

## Repository policy

- Commit source code, documentation, `pyproject.toml`, `uv.lock`, Compose configuration, and safe example configuration.
- Do not commit secrets, `.env`, local databases, Docker volumes, uploaded images, logs, build output, or production credentials.
- Keep development credentials separate from production credentials.
- Do not put real credentials in `compose.yaml` or committed files.
- Commit `.env.example` with safe placeholders.

## Verification

After an implementation change:

1. Format Python with Black.
2. Run Flake8.
3. If an HTML Jinja template changed, run `djlint <template_path> --profile=jinja --lint` and safely repair any errors. Then run `djlint <template_path> --profile=jinja --reformat`. Do not run djLint on `.sparql` files. If a SPARQL template changed, run the Jinja compilation and rendered SPARQL parser tests.
4. If any JavaScript changed, run `python format_javascript.py`.
5. Run the relevant automated tests when they exist.
6. Report checks that could not run.
7. Summarize changed files and important decisions.

## Change control

- Before implementing a new feature or a substantial codebase change, assess the need, scope, and tradeoffs. Challenge unnecessary complexity. Suggest a simpler solution when practical.
- Make the smallest change that completes the task.
- Preserve existing public interfaces unless the task requires a change.
- Do not resolve an open architectural decision without user approval.
- Do not create commits, tags, releases, deployments, or pushes unless requested.
- Never discard uncommitted user changes to complete a Git operation.
