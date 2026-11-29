# Software Engineering Tutor

A personal training site about software engineering, built with [Zensical](https://zensical.org).

> [!WARNING]
> **All content in this repository was written by AI.** That includes every page, code example, diagram and command output. AI can make mistakes: a command may be wrong, a version may be out of date, or an explanation may be incomplete. Do not take anything here verbatim. Check important facts against the official documentation, and run commands in a safe place before you rely on them.

It covers:

- **Fundamentals**: registers, stack, heap, memory, encodings, and more.
- **Toolbox**: terminal, shell, tmux, Neovim, mise and dotfiles, under the hood.
- **Git**: how Git works internally (objects, refs, index, packfiles, merging, remotes, recovery).
- **Go**: from basic to expert, with an enterprise focus (project layout, tooling, testing, CLIs, services).
- **Linux**: system calls, file descriptors, filesystems, signals, namespaces, cgroups, systemd, debugging.
- **Networking**: packets, TCP, DNS, TLS, HTTP/1.1 to HTTP/3, load balancers, debugging.
- **Containers**: images and layers, building images, runtimes, networking, security.
- **Kubernetes**: from the API server and reconciliation to storage, scheduling, packaging and operators.
- **Databases**: PostgreSQL storage, indexes, transactions, MVCC, query planning, migrations, Go and SQL, replication.
- **Distributed systems**: failures, time, consistency, retries, messaging, outbox and sagas, Raft, caching.
- **Observability**: logs, metrics, traces, SLOs and alerting, profiling.
- **Testing and validation**: specifications as tests, properties and fuzzing, mutation testing, static analysis, quality gates, testing in production without QA or UAT.
- **CI/CD and delivery**: pipelines, reproducible builds, trunk-based development, versioning and releases (SemVer, Conventional Commits, release-please), feature flags, deployments, GitOps, IaC.
- **Security**: threat modeling, cryptography, authentication, authorization, secrets, supply chain, web and API security.
- **Secure delivery**: GitHub repository settings, signed commits and tags, GitHub Actions security, third-party dependencies, artifact signing and attestations, a secure pipeline from commit to deploy.
- **Architecture**: trade-offs, HTTP and gRPC APIs, evolving APIs, boundaries, domain modeling, decision records.
- **Algorithms**: complexity, hashing, trees, heaps, graphs, sorting, probabilistic structures.
- **AI engineering**: how LLMs work, prompting, coding agents, reviewing AI-written code, building with LLMs in Go.

Style: professional, in plain and simple English, with depth: every page explains why, not only how. When a page uses a term it has not explained yet, add a short collapsed `??? term "<term>"` callout at its first use, so readers who know it keep reading.

## Getting started

Install [mise](https://mise.jdx.dev), then:

```sh
mise install       # install all tools (incl. bun)
mise run install   # install prettier + markdownlint with bun
mise run serve     # live preview at http://localhost:8000
```

## Tasks

Every task runs with `mise run <task>`. The `Makefile` wraps each one, so `make <task>` works too. Run `make help` to list them.

| Task           | What it does                                                           |
| -------------- | ---------------------------------------------------------------------- |
| `install`      | Install lint/format tools with bun                                     |
| `serve`        | Serve the site with live reload                                        |
| `build`        | Build the static site into `site/`                                     |
| `ebook`        | Build an EPUB ebook from the site into `.cache/ebook/`                 |
| `ebook:check`  | Validate the ebook with EPUBCheck (`make ebook-check`)                 |
| `fmt`          | Format Markdown, YAML and Go code                                      |
| `fmt:check`    | Check formatting (`make fmt-check`)                                    |
| `lint`         | Lint Markdown and GitHub workflows (`actionlint`, `zizmor`)            |
| `make:check`   | Check every mise task has a Makefile target (`make make-check`)        |
| `test`         | Test the site (nav, links, anchors, AI disclaimer) and the ebook       |
| `go:check`     | Vet, lint, race-test, `go mod verify`, `govulncheck` (`make go-check`) |
| `secrets`      | Scan the whole Git history for secrets with `gitleaks`                 |
| `pre-commit`   | Scan staged changes for secrets (use as a Git pre-commit hook)         |
| `github:apply` | Apply the GitHub settings and rulesets (`make github-apply`)           |
| `github:check` | Compare GitHub settings with the repository (`make github-check`)      |
| `check`        | Format, lint, build, tests, ebook check, Go checks, secret scan (CI)   |
| `pr`           | All checks, then `./commit.sh` if present and executable               |
| `clean`        | Remove build output                                                    |

## Ebook

`mise run ebook` turns the built site into one EPUB file: the nav order is the chapter order, and the Mermaid diagrams are drawn to SVG. It needs `pandoc` (from `mise install`) and draws the diagrams with headless Chrome, which it downloads once into `.cache/browsers/` (the right build for Linux or macOS). On macOS it needs nothing else. On Debian or Ubuntu, Chrome needs a few system libraries: `sudo apt install libnss3 libasound2t64`. Ubuntu 23.10 and later also block the user namespaces that Chrome's sandbox needs; `sudo sh scripts/chrome-apparmor.sh` allows them for this one Chrome binary (CI does the same). `mise run ebook:check` validates the EPUB with [EPUBCheck](https://www.w3.org/publishing/epubcheck/); it skips the check when EPUBCheck or Java is not installed, except in CI.

Each release attaches the ebook to its [GitHub release](https://github.com/johankees/software-engineering-tutor/releases), with a build provenance attestation. Check a download with `gh attestation verify <file>.epub --repo johankees/software-engineering-tutor`.

## Contributing and security

Changes reach `main` only through a pull request: every commit signed, all checks green, squash merge. The repository follows its own [Secure delivery](docs/secure-delivery/index.md) chapter; see `.github/rulesets/`, `scripts/github-settings.sh` and the workflows. Install the secret-scanning hook once with `mise generate git-pre-commit --write --task pre-commit`.

Report security problems privately, as described in [SECURITY.md](SECURITY.md).

## License

- **Content** (everything in `docs/`, the site and the ebook): [CC0 1.0](LICENSE-CONTENT). It is in the public domain: copy, change, translate or sell it, with or without credit.
- **Code** (the Go project in `examples/`, the scripts, workflows and build files): [MIT](LICENSE).
