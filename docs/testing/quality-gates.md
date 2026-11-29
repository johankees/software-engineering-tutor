# Quality gates

## Why care?

Every team has checks. Fewer teams have gates. The difference shows on a busy Friday:

- "CI is red, but it's only the flaky test. Merge it."
- "The linter has 200 warnings anyway, one more doesn't matter."
- "Coverage dropped, but the total is still 81%, above the limit."
- "The agent says all tests pass." (It ran `go test`, without `-race`, on one package.)

A **quality gate** is a check that **blocks** a change until it passes. No person decides, in the moment, to skip it. Without a test phase before release ([the chapter introduction](index.md#where-qa-and-uat-went)), the gates are what stands between a pull request and production. They have to be strict, and, because they are strict, they have to be **trustworthy**: fast, deterministic, and clear about what failed.

## The idea: a check plus enforcement

A gate has two parts:

1. **A check** that answers one question with yes or no: "do all tests pass with `-race`?", "is every commit signed?", "is the PR title a Conventional Commits header?"
2. **Enforcement** that makes the answer binding. On GitHub this is a **ruleset** with **required status checks**: the merge button stays disabled until each named check is green on the latest commit (see [Configuring a GitHub repository](../secure-delivery/github-repositories.md)).

A check without enforcement is advice. Enforcement without a good check is a lottery. A good gate has these properties:

| Property                                      | Why it matters                                                                         |
| --------------------------------------------- | -------------------------------------------------------------------------------------- |
| **Deterministic**                             | Same code, same result. A gate that fails at random teaches people to re-run it.       |
| **Fast**                                      | Minutes, not hours. A slow gate makes people batch changes, and big changes are risky. |
| **Explains the failure**                      | It says which line, which rule, how to fix it. "Exit code 1" is not a message.         |
| **Runs locally too**                          | The developer or agent runs the same command before pushing (`make pr` here).          |
| **Can't be weakened by the change it judges** | The rules come from the base branch, not from the pull request.                        |
| **Has an owner**                              | Somebody fixes it when it breaks, and decides when its rules change.                   |

The fifth property is easy to forget. If a pull request can edit the script that checks it, the gate checks nothing. This repository's signature check and PR-title check both read their script from the **base** commit (`git show "$BASE:scripts/..."`), so a PR can't change its own judge.

## Under the hood: gates at each stage

Not every check belongs in every stage. The rule of thumb: **the earlier the stage, the faster the check must be**.

```mermaid
flowchart LR
    L[Local<br/>seconds] --> PR[Pull request<br/>minutes]
    PR --> M[Merge to main]
    M --> N[Nightly<br/>hours]
    M --> D[Deploy:<br/>canary, synthetic]
    N -.->|finding| ISSUE[Issue / PR]
    D -.->|bad signal| RB[Rollback]
```

| Stage            | Typical checks                                                                                                                   | Blocks                         |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------- | ------------------------------ |
| **Local**        | format, `go vet`, unit tests of the changed package, secret scan of staged files                                                 | the commit                     |
| **Pull request** | full test suite with `-race`, linters, security scanners, spec unchanged, diff coverage, PR title, signatures, dependency review | the merge                      |
| **Nightly**      | long fuzzing, full mutation testing, full history secret scan, vulnerability scan of everything                                  | nothing directly: opens issues |
| **Deploy**       | canary analysis against the SLO, synthetic checks after each step                                                                | the rollout                    |

The nightly stage is not a gate on a PR. It is a safety net for slow checks, and it creates work: a fuzz crash becomes an issue, with the failing input attached. The deploy stage is a gate on the **release** of a change to users, and the topic of the [next page](testing-in-production.md).

### The gates of this repository

This site follows the rules it teaches. The `main` ruleset (`.github/rulesets/main.json`) requires these checks on every pull request, with squash merge, signed commits and linear history:

| Required check              | What it runs                                                                                                                                    |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| **Check**                   | `mise run check`: format, Markdown and workflow lint, site build, site tests, Go vet, lint, race tests, `govulncheck`, full-history secret scan |
| **Workflow audit (online)** | `zizmor` with GitHub API access: impostor commits, known-vulnerable actions                                                                     |
| **Commit signatures**       | every commit in the PR is signed by a key in `.github/allowed_signers`                                                                          |
| **Dependency review**       | new dependencies: known vulnerabilities, licences, OpenSSF Scorecard                                                                            |
| **PR title**                | the title is a Conventional Commits header (it becomes the commit on `main`)                                                                    |

`make pr` runs the same `check` task locally before anything is pushed. So the developer, a coding agent and CI all run one command, and get one answer.

## Diff coverage: test the change, not the code base

A common gate is "coverage must be at least 80%". It has two problems. It punishes a team for old untested code that nobody touched. And it lets new untested code in, as long as the total stays high. A 200-line change with no tests at all hardly moves the total of a large code base.

**Diff coverage** asks a better question: of the statements **this change added or modified**, how many did a test run? It needs two inputs that Go and Git already produce:

- `go test -coverprofile=cover.out` writes one line per code block: file, start and end position, number of statements, and how often it ran:

  ```text
  mode: set
  example.com/shop/internal/refund/refund.go:33.2,33.19 1 1
  example.com/shop/internal/refund/refund.go:34.3,35.1 1 1
  ```

- `git diff --unified=0 main` lists the changed line ranges, in hunk headers like `@@ -35,0 +37,3 @@`: three new lines, starting at line 37.

A tool joins the two. Here is the core of one, with only the standard library:

```go
func run(base, profile string, minPct float64) (bool, error) {
	changed, err := changedLines(base)
	if err != nil {
		return false, err
	}
	blocks, err := readProfile(profile)
	if err != nil {
		return false, err
	}
	var covered, total int
	for _, file := range slices.Sorted(maps.Keys(changed)) {
		for _, b := range blocks[file] {
			// A block counts when any of its lines changed.
			if !slices.ContainsFunc(changed[file], func(l int) bool { return l >= b.start && l <= b.end }) {
				continue
			}
			total += b.stmts
			if b.covered {
				covered += b.stmts
			} else {
				fmt.Printf("not covered: %s:%d-%d\n", file, b.start, b.end)
			}
		}
	}
	if total == 0 {
		fmt.Println("no changed statements")
		return true, nil
	}
	pct := 100 * float64(covered) / float64(total)
	fmt.Printf("changed statements covered: %d/%d (%.1f%%), minimum %.0f%%\n", covered, total, pct, minPct)
	return pct >= minPct, nil
}

var hunk = regexp.MustCompile(`^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@`)

// changedLines returns, per file, the line numbers that the diff from base adds or changes.
func changedLines(base string) (map[string][]int, error) {
	out, err := exec.Command("git", "diff", "--unified=0", "--no-color", base, "--", "*.go", ":!*_test.go").Output()
	if err != nil {
		return nil, fmt.Errorf("git diff: %w", err)
	}
	lines := map[string][]int{}
	var file string
	sc := bufio.NewScanner(bytes.NewReader(out))
	for sc.Scan() {
		text := sc.Text()
		if name, ok := strings.CutPrefix(text, "+++ b/"); ok {
			file = name
			continue
		}
		m := hunk.FindStringSubmatch(text)
		if m == nil {
			continue
		}
		start, _ := strconv.Atoi(m[1])
		count := 1
		if m[2] != "" {
			count, _ = strconv.Atoi(m[2])
		}
		for l := start; l < start+count; l++ {
			lines[file] = append(lines[file], l)
		}
	}
	return lines, sc.Err()
}
```

`readProfile` (not shown) parses the profile lines with `fmt.Sscanf`, and removes the module path from the file names (from `go list -m`), so that they match the paths in the diff. The whole tool is about 140 lines.

### Try it: a new rule without a test

A developer adds rule R6 to the refund code from [page 1](specs-as-tests.md): sale items can only be returned within 14 days. The code change is three lines, and no test:

```diff
@@ -35,0 +37,3 @@ func Amount(r Request) (Cents, error) {
+	if r.Sale && age > 14*day {
+		return 0, ErrWindowClosed // R6: sale items only within 14 days
+	}
```

```sh
go test -coverprofile=cover.out ./... && diffcover main cover.out; echo "exit $?"
```

```text
ok  	example.com/shop/internal/refund	0.004s	coverage: 91.7% of statements
not covered: internal/refund/refund.go:38-39
changed statements covered: 2/3 (66.7%), minimum 80%
exit 1
```

Total coverage is 91.7%: a classic "above 80%" gate would pass. The diff gate fails, and names the exact lines: the `return` of the new rule never ran. Add the two edge cases for R6 to the spec (day 14 and day 15, for a sale item):

```text
ok  	example.com/shop/internal/refund	0.004s	coverage: 100.0% of statements
changed statements covered: 3/3 (100.0%), minimum 80%
exit 0
```

Diff coverage still has the weakness of all coverage: it shows that the new code **ran**, not that it was **checked**. Pair it with mutation testing on the same changed lines ([Mutation testing](mutation-testing.md#mutation-testing-in-ci)) when the code matters.

## Flaky tests: the enemy of every gate

A **flaky test** passes and fails on the same code. Here is a typical one. It depends on map order, which Go randomizes on purpose:

```go title="tags_test.go"
// Tags joins the names of the tags that are set.
func Tags(set map[string]bool) string {
	var names []string
	for name, on := range set {
		if on {
			names = append(names, name)
		}
	}
	return strings.Join(names, ",")
}

func TestTags(t *testing.T) {
	got := Tags(map[string]bool{"gift": true, "sale": true, "export": false})
	if got != "gift,sale" {
		t.Errorf("Tags() = %q, want %q", got, "gift,sale")
	}
}
```

```sh
go test ./...
```

```text
ok  	example.com/flaky	0.002s
```

It passed. Run it 1,000 times and count the failures:

```sh
go test -count=1000 ./... 2>&1 | grep -c -- '--- FAIL'
```

```text
142
```

A second run gave 144. So the test fails about one time in seven. In a suite of 2,000 tests, a handful of such tests make almost every CI run red for no reason. People then learn the most dangerous habit a team can have: **re-run until green**. After that, a real failure is also re-run until it happens to pass.

A policy that keeps gates trustworthy:

1. **Measure before you trust.** Run new or changed tests with `-count=100 -shuffle=on` (and `-race`) before merging them. `-shuffle=on` changes the test order, which finds tests that depend on each other.
2. **Quarantine, don't ignore.** When a test is found flaky, skip it with a link to an issue: `t.Skip("flaky: #1234")`. The gate becomes reliable again at once, and the issue has an owner.
3. **Fix or delete within a fixed time**, for example two weeks. A test that is skipped forever is a test you don't have.
4. **No automatic retries for unit tests.** A retry hides the problem and doubles the time. Retries can make sense for tests that talk to real networks, and then they must be counted and reported.
5. **Fix the cause.** Here: sort the names (`slices.Sort(names)`) in the code, if the order matters to callers, or compare as a set in the test, if it doesn't. Common other causes: real time and `time.Sleep` (use `testing/synctest`, see [Testing](../go/testing.md#testing-time-testingsynctest)), shared global state, ports and files used by parallel tests.

## Gates for AI-written changes

An agent's pull request goes through the same gates as a person's. No exceptions, and no extra trust because "the agent ran the tests". A few gates matter more for generated code:

- **Spec unchanged.** The PR doesn't modify `spec_test.go` files without the `spec-change` label (see [Protecting the spec](specs-as-tests.md#protecting-the-spec)).
- **Changed tests are visible.** A CI step lists modified or deleted test files, so a reviewer reads them first ([Reviewing AI-written code](../ai-engineering/reviewing-ai-code.md#test-integrity)).
- **New suppressions are visible.** New `//nolint`, `t.Skip`, `//go:build ignore` and raised timeouts are ways to make a check go away. List them in the PR.
- **Diff size.** A gate or a warning when a PR changes more than, say, 400 lines. Big diffs are not reviewed well, and agents produce them easily.
- **The same command locally.** The agent's instructions say: run `make pr` (or your equivalent), and don't finish until it passes. Then CI confirms; it doesn't discover.

## Traps

!!! warning "Trap 1: a gate that can be bypassed"

    An admin bypass, a "skip CI" label or a manual override "for emergencies" will be used on a normal Tuesday. If a
    bypass must exist, it should be rare, logged and reviewed. This repository's `main` ruleset has no bypass actors.

!!! warning "Trap 2: total coverage thresholds"

    "At least 80%" blocks the wrong PRs (small ones in old code) and lets the wrong ones through (big untested ones in
    a well-tested code base). Gate on the change: diff coverage, and mutation score on changed lines.

!!! warning "Trap 3: one slow giant job"

    A 40-minute CI job that does everything makes people batch changes. Split it: fast checks first and in parallel,
    slow ones on a schedule. Cache dependencies, not results.

!!! warning "Trap 4: non-required checks"

    A check that runs but is not required gets ignored as soon as it is red. Either make it required, or turn it into
    a nightly job that opens issues. A red check that nobody acts on trains people to ignore red.

## Check yourself

??? question "1. What turns a CI check into a gate?"

    Enforcement: the check is required (for example, a required status check in a ruleset), so the change can't merge
    until it passes. A check that people can ignore is advice.

??? question "2. Why should a gate read its rules from the base branch?"

    Otherwise the pull request could change the rules that judge it: weaken the script, change the allow-list.
    Reading the script from the base commit makes the gate independent of the change.

??? question "3. Total coverage is 91.7%, diff coverage is 66.7%. What does that tell you?"

    The code base as a whole is well tested, but the new change is not: a third of the changed statements never ran in
    any test. The new rule's branch has no test case.

??? question "4. A test fails one time in seven. What do you do today, and what within two weeks?"

    Today: quarantine it (`t.Skip` with an issue link) so the gate is reliable again. Within two weeks: find and fix the
    cause (here, map order), or delete the test. Don't add automatic retries.

??? question "5. Which checks belong in a nightly run instead of every pull request?"

    Slow or open-ended ones: long fuzzing runs, full mutation testing, full-history scans. They open issues instead of
    blocking a merge.

## Recap

- A gate is a check plus enforcement. Required status checks in a ruleset make CI binding.
- Good gates are deterministic, fast, explain failures, run locally, can't be changed by the PR they judge, and have an owner.
- Put fast checks early (local, PR) and slow ones on a schedule (nightly). The deploy stage gates the release.
- Gate on the change: diff coverage shows untested new lines that total coverage hides.
- Flaky tests destroy trust in gates. Measure with `-count`, quarantine with an issue, fix the cause, never retry silently.
- AI-written changes pass the same gates, plus visibility for changed specs, tests and suppressions.
