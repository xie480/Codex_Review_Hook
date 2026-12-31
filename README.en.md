<h1 align="center">Codex Task Review</h1>

<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong></p>

**Generate Git snapshots at task boundaries and run read-only Codex Review on changes that need attention.**

Codex Task Review is an independent Codex plugin. It saves a repository snapshot at task start and compares only the changes made during the current task at completion. Tasks matching the review rules are checked by `codex exec --output-schema`, and the results are written to a Markdown report inside the repository.

The plugin does not modify user files or the actual Git Index, nor does it automatically stage or commit changes. It waits until the task and its follow-up requests are complete before starting the Reviewer, and returns results via a Hook notification. Review failure does not stop the main task from continuing.

> Install the plugin through the GitHub Marketplace or a local repository. It includes Codex lifecycle Hooks, which must be inspected and trusted in Codex before they can run. Plugins containing lifecycle Hooks cannot currently be submitted to the public OpenAI plugin catalog.

## Workflow

1. `UserPromptSubmit` saves the starting Git snapshot and task request for the current session. Follow-up requests arriving before completion in the same session retain this snapshot and append to the task description.
2. Every `Stop` first checks for the hidden completion marker in the assistant's last message. Without it, task state is preserved and snapshots and Review are skipped; the assistant emits the marker only when the task and all follow-ups are confirmed complete.
3. After automatic context compaction, the `SessionStart` Hook reinjects the completion protocol so the constraint is not lost.
4. Upon completion, the plugin creates a final snapshot and calculates the task-level diff between starting and final Trees. A local classifier skips no-change tasks, ordinary documentation, small low-risk fixes, and purely visual UI changes. Complex tasks, high-risk changes, and UI business logic trigger Reviewer.
5. Reviewer runs `codex exec --ephemeral --sandbox read-only --output-schema <schema> -` in a read-only temporary workspace and receives only the current task diff.
6. The plugin writes `.codex/reviews/code-review-YYYY-MM-DD-HH-mm-ss.md` in the repository.

The report is written after calculating the final snapshot and diff, so it is not included in the same task diff that produced it. The plugin does not change the target repository's `.gitignore`. To keep reports from appearing as untracked files, manually ignore `.codex/reviews/` in that repository.

When the main thread is interrupted, Interrupt deletes only the current session's active snapshot state. See [Codex Hooks](https://learn.chatgpt.com/docs/hooks) for event fields and context injection semantics.

## Current Session Feedback

While the Stop Hook runs, Codex displays Hook status text. Before task completion, the Hook only retains the snapshot and does not start Reviewer. After completion, it runs the read-only Reviewer synchronously only for changes requiring review. Reviewer CLI output is not streamed line by line.

After Reviewer succeeds or fails, the plugin writes the Markdown report, then returns the overall result, findings grouped by P0–P3, and the full report path via a Hook notification. No findings, review failure, and report-writing failure are distinctly labeled; failure is never described as a pass. Overlong summaries prioritize high-severity content and direct users to the complete report.

By default this feature only returns review results to the current session and does not automatically fix code. Skipped tasks return the reason and do not separately invoke the main Agent. The status text spans the entire Stop flow, so it may briefly appear while the task is incomplete.

Reviewer runs in a read-only temporary workspace. Original task snapshots, Git Index, and report-writing order remain unchanged.

## Requirements

- Codex CLI with support for `codex plugin`, lifecycle Hooks, and `codex exec --output-schema`.
- Git 2.x; Git for Windows is recommended on Windows.
- Python 3.10 or newer. Windows uses `py -3`; macOS/Linux uses `python3`.
- Plugin Hooks execute only in the local Codex environment. Installation does not deploy cloud Hook scripts.

This project uses only the Python standard library; tests use `unittest` and require no third-party Python packages.

## Plugin Manifest and Compatibility

The repository uses `.codex-plugin/plugin.json` as the primary Codex manifest, omitting root `plugin.json`. In the currently verified Codex plugin loader, Agent Plugins format returns an empty plugin Hook list. The Codex-compatible manifest can declare `hooks` and load `hooks/hooks.json`. To ensure lifecycle Hooks work, this project therefore does not currently provide an Agent Plugins portable manifest.

This choice is based on current Codex CLI loading behavior. If Codex later supports loading plugin Hooks from the portable format, restore the root manifest and re-verify installation. See [Codex plugin packaging](https://developers.openai.com/plugins/build/plugins), [Hooks documentation](https://developers.openai.com/codex/hooks), and the [Codex plugin loader](https://github.com/openai/codex/blob/main/codex-rs/core-plugins/src/loader.rs#L3853-L3873).

Plugin Hooks are unmanaged Hooks. Installing or enabling a plugin does not automatically trust them. Before first use, enter `/hooks` in the Codex CLI to inspect and trust the current definitions. After updating Hook scripts, Codex may require another review.

## Repository Structure

```text
.
├── .agents/plugins/marketplace.json
├── .codex-plugin/plugin.json
├── assets/codex-task-review.svg
├── codex_task_review/
├── examples/
├── hooks/
├── tests/
├── LICENSE
└── README.md
```

## Installation

Add the Marketplace from GitHub and install the plugin:

```powershell
codex plugin marketplace add https://github.com/xie480/Codex_Review_Hook --ref main
codex plugin add codex-task-review@codex-task-review-marketplace
codex plugin list
```

The repository's Marketplace manifest points to the root plugin source: `https://github.com/xie480/Codex_Review_Hook.git`.

CLI installation only registers and installs the plugin, without bypassing the Hook trust process. In Codex, open `/hooks`, inspect commands and plugin paths for `UserPromptSubmit`, `Stop`, and `Interrupt`, then trust the group.

If you modify the plugin locally, you can create a local Marketplace pointing to the plugin directory. Marketplace `source.path` must start with `./` and stay within the Marketplace root. Remote installations use the repository's `.agents/plugins/marketplace.json`.

## Update

Refresh the GitHub Marketplace snapshot:

```powershell
codex plugin marketplace upgrade codex-task-review-marketplace
```

Restart the Codex session after updating the Marketplace and run `codex plugin list` to check installation status. If the plugin still shows an older version, remove it and reinstall:

```powershell
codex plugin remove codex-task-review@codex-task-review-marketplace
codex plugin add codex-task-review@codex-task-review-marketplace
```

Updated Hook definitions require review and trust again.

## Uninstall

Remove the plugin; if no longer using the source, remove the Marketplace too:

```powershell
codex plugin remove codex-task-review@codex-task-review-marketplace
codex plugin marketplace remove codex-task-review-marketplace
```

## Configuration

Project-level configuration lives at `.codex/task-review.json`. Copy `examples/task-review.json` into that path in the target repository and adjust as needed:

```powershell
New-Item -ItemType Directory -Force .codex | Out-Null
Copy-Item examples/task-review.json .codex/task-review.json
```

Defaults:

| Setting | Default | Purpose |
|---|---:|---|
| `skip_simple_bugfix` | `true` | Skip simple bug fixes within the thresholds |
| `skip_pure_ui` | `true` | Skip purely visual UI changes |
| `max_bugfix_files` | `3` | Maximum file count for simple fixes |
| `max_bugfix_changed_lines` | `80` | Maximum changed lines for simple fixes |
| `force_review_marker` | `[review:force]` | Force Reviewer in the task prompt |
| `report_directory` | `.codex/reviews` | Repository report directory; absolute or out-of-bound paths are rejected |
| `review_timeout` | `600` seconds | Per-model-call timeout. Stop's outer budget is 660 seconds, with time reserved for snapshots and reports |
| `review_model` | `null` | Optional Reviewer model; omitted or null uses the Codex CLI default selection |
| `review_reasoning_effort` | `null` | Optional reasoning effort for Reviewer; omitted or null uses the Codex CLI default |
| `max_diff_bytes` | `1048576` bytes | Maximum diff before starting Reviewer |

Set `review_model` to a model supported by Codex CLI using --model. When unset, exec's default model applies, and the native global review_model setting does not automatically apply. `review_reasoning_effort` is passed to Codex's `model_reasoning_effort` configuration option; allowed values depend on the current CLI and model. Overrides apply only to this Reviewer invocation and do not rewrite global Codex settings. An explicitly configured empty string or non-string prompts a configuration error, skips Reviewer, and clears task state.

Unconfigured high-risk keywords and paths use built-in defaults.

## Skip Rules

For example, if a README gains 50,000 lines and code changes by two lines, the default classification considers only those two lines of code. A permission check still requires review even if just one line changes.

1. Identical starting and ending Trees terminate directly. If changes exist and the prompt includes [review:force], retain the entire patch, including documentation.
2. Ordinary Markdown, RST, and AsciiDoc-only modifications are skipped. Mixed changes exclude these docs before calculating file count, changed lines, and patch bytes. Reports list excluded items. Risk paths and control files such as AGENTS.md and SKILL.md are retained.
3. Risk paths and keywords, code deletion or rename, complex tasks, control flow, and UI business logic trigger review. Pure presentation changes and recognizable ordinary whole-line comments are skipped by default.
4. Clearly low-risk bug fixes default to a limit of three files and 80 lines. If code cannot be classified, continue reviewing it. Projects may disable skip_simple_bugfix or skip_pure_ui.

For documentation that participates in builds or has executable semantics, add the paths to project high_risk_paths, or apply the force marker for the task. Custom project path lists replace defaults.

## Report Example

See [examples/code-review-example.md](examples/code-review-example.md) for a full example. Reports contain task metadata, BASE/FINAL Trees, file statistics, P0–P3, checked and unchecked sections, remediation suggestions, and bounded raw Reviewer output. Reports use UTF-8; concurrent reports in the same second get suffixes such as `-02`, without overwriting existing files.

[Structured output](https://learn.chatgpt.com/docs/non-interactive-mode) constrains each finding's summary, source/root cause, file, version, line number, trigger conditions, impact, evidence, proposed remediation, regression tests, and confidence. The plugin checks FINAL added lines or BASE deleted lines against the Git patch and refers to actual changes. Location verification only confirms code exists; business judgments still require review.

Empty output, invalid JSON, missing evidence fields, mismatched locations, or output exceeding 64 KiB mark the entire review incomplete. Reports retain length-limited raw output. Read-only review does not execute project tests.

Empty severity levels explicitly show “未发现” (No findings). If Reviewer fails, reports mark review incomplete instead of claiming success. Report-writing failures also do not prevent the main task from continuing.

## FAQ

### The Plugin Is Installed but No Snapshot Is Recorded

Confirm project Hooks are enabled, then inspect and trust the plugin Hook definitions in `/hooks`. Codex does not automatically trust newly installed plugin Hooks.

### Reviewer Did Not Run

The task may match a no-change, simple fix, or purely visual UI skip rule. Stop Hook writes the classification reason in the Codex message. High-risk paths, complex tasks, and UI diffs with detected logical behavior enter Review.

### Reports Appear in `git status`

Reports are written to the target repository's `.codex/reviews/`. The plugin does not rewrite that repository's `.gitignore`. To ignore the reports, add this line to the target repository's `.gitignore`:

```gitignore
.codex/reviews/
```

### The Target Repository Has No HEAD

Task snapshots need a Git repository and a committed baseline. If there is no initial commit, the plugin skips safely and reports the reason.

### High-Risk Rules Produce False Positives or False Negatives

Rules rely on the prompt, paths, diff keywords, and file scale, not complete static analysis. Adjust `.codex/task-review.json` or add `[review:force]` to the task prompt.

## Windows Troubleshooting

- **Python not found:** Run `py -3 --version` in PowerShell. If it fails, install Python 3 and enable Python Launcher; Hook commands use `py -3`.
- **Git not found:** Run `git --version` and ensure Git for Windows is in `PATH`.
- **Codex reports an untrusted Hook:** Open `/hooks`, inspect script paths and commands, and then trust them.
- **Review timeout:** Check project `review_timeout` and ensure `codex exec --help` works.
- **Paths contain spaces or Chinese characters:** Hook commands quote the `${PLUGIN_ROOT}` path, and reports use UTF-8. Still ensure Git for Windows and Python use a UTF-8 environment.

## Local Development and Testing

```powershell
py -3 -m unittest discover -s tests -v
py -3 -m compileall -q codex_task_review hooks tests
```

Tests use temporary repositories and fake Reviewer results; they do not call real Codex models.

## GitHub Publishing

The project is published in a public GitHub repository and can be installed through Codex CLI Marketplace. Since the plugin contains lifecycle Hooks, it is not eligible for submission to the public OpenAI plugin catalog.

The project repository is [xie480/Codex_Review_Hook](https://github.com/xie480/Codex_Review_Hook). If a local clone already exists, set its remote and push subsequent commits as follows:

```powershell
git remote set-url origin https://github.com/xie480/Codex_Review_Hook.git
git push -u origin main
```

Then follow Installation to add the Marketplace and install the plugin. A public GitHub repository is not the same as publishing in the OpenAI public plugin catalog, which has a separate submission and review process; plugins containing lifecycle Hooks are currently ineligible.

## License

[MIT License](LICENSE)
