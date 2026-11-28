# Static analysis

## Why care?

Tests check the cases somebody wrote. **Static analysis** reads the code itself, every line, without running it, and looks for patterns that are known to be wrong. It finds whole classes of bugs at once: every copied mutex, every format string with too few arguments, every SQL query built with `+`.

Three things make it more important with AI-written code:

- **Volume.** An agent produces more code than a person can read closely. A machine reads all of it, in seconds, the same way every time.
- **Plausible but wrong.** Generated code often looks like code from the training data, including its old mistakes: `math/rand` for tokens, string-built SQL, ignored errors.
- **Hidden behavior.** A helper function or a new dependency can do more than its name says: start a process, call the network. Capability analysis shows that without reading every line.

This page shows four layers: `go vet`, a security scanner (`gosec`), a capability scanner (`capslock`), and a checker you write yourself for a rule of your own project. The everyday linter setup with `golangci-lint` is in [Tooling and quality](../go/tooling-and-quality.md).

## The idea: rules that read code

A static analyzer turns source code into a structure it can reason about, then checks rules against it:

1. **Tokens and syntax tree.** `go/parser` turns text into an **abstract syntax tree** (AST): a tree of nodes like "function call", "binary expression", "identifier". Rules at this level see the _shape_ of the code.
2. **Types.** `go/types` adds what each name **means**: this `Now` is the function `time.Now`, this `mu` has type `sync.Mutex`. Rules at this level can't be fooled by renamed imports.
3. **Data flow and call graph.** More advanced tools follow values through the program ("does user input reach this SQL call?") and calls between functions ("can this package reach `os/exec`?").

Every rule makes a trade-off between two kinds of error:

- A **false positive** is a warning about correct code. Too many, and people stop reading the warnings.
- A **false negative** is a real bug that the rule misses.

`go vet` is tuned for almost no false positives: when it warns, believe it. Security scanners accept more false positives, because a missed injection costs more than a look at a harmless line. The right policy follows from that: `go vet` warnings always block; security findings block, with a documented way to accept a reviewed one.

## Under the hood: four layers on one file

Here is a store package with four problems in it. Each one is a common pattern in real code, human-written and generated:

```go
// Package store reads orders from SQL.
package store

import (
	"context"
	"database/sql"
	"fmt"
	"math/rand"
	"sync"
)

// Store caches order counts per customer.
type Store struct {
	mu     sync.Mutex
	db     *sql.DB
	counts map[string]int
}

// Snapshot returns a copy of the store for a report.
func (s *Store) Snapshot() Store {
	s.mu.Lock()
	defer s.mu.Unlock()
	return *s
}

// OrdersFor returns the IDs of the customer's orders.
func (s *Store) OrdersFor(ctx context.Context, customer string) ([]string, error) {
	q := "SELECT id FROM orders WHERE customer = '" + customer + "'"
	rows, err := s.db.QueryContext(ctx, q)
	if err != nil {
		return nil, fmt.Errorf("orders for %s: %w", customer)
	}
	defer rows.Close()
	var ids []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}

// NewToken returns a token for a password-reset link.
func NewToken() string {
	return fmt.Sprintf("%016x", rand.Int63())
}
```

It compiles without a warning: `go build ./...` prints nothing.

### Layer 1: `go vet`

```sh
go vet ./...
```

```text
internal/store/store.go:23:9: return copies lock value: example.com/shop/internal/store.Store contains sync.Mutex
internal/store/store.go:31:42: fmt.Errorf format %w reads arg #2, but call has 1 arg
```

- **`copylocks`**: `return *s` copies the whole struct, including the mutex. The copy's mutex may be in the locked state (it is, here: the copy is made while `s.mu` is held). Anybody who calls `Lock` on the copy waits forever. It also copies the map header, so the "snapshot" shares its map with the live store: not a snapshot at all.
- **`printf`**: the format has two verbs (`%s` and `%w`) and the call has one argument. The error message would say `%!w(MISSING)`, and, worse, `errors.Is(err, sql.ErrNoRows)` would be false, because nothing is wrapped.

`go vet` runs a fixed set of **analyzers** (`go tool vet help` lists them). `go test` runs a small, very safe subset of them automatically before every test run. Run the full `go vet ./...` in CI, and treat every finding as a failure.

### Layer 2: security with `gosec`

`gosec` looks for security problems. This repository pins it in `mise.toml`:

```sh
gosec -quiet ./...
```

```text
[.../internal/store/store.go:47] - G404 (CWE-338): Use of weak random number generator (math/rand or math/rand/v2 instead of crypto/rand) (Confidence: MEDIUM, Severity: HIGH)
    46: func NewToken() string {
  > 47: 	return fmt.Sprintf("%016x", rand.Int63())
    48: }

[.../internal/store/store.go:28] - G202 (CWE-89): SQL string concatenation (Confidence: HIGH, Severity: MEDIUM)
    27: func (s *Store) OrdersFor(ctx context.Context, customer string) ([]string, error) {
  > 28: 	q := "SELECT id FROM orders WHERE customer = '" + customer + "'"
    29: 	rows, err := s.db.QueryContext(ctx, q)

Summary:
  Files  : 1
  Lines  : 48
  Nosec  : 0
  Issues : 2
```

(Paths shortened.) Both findings are real:

- **G404**: `math/rand` is predictable. Somebody who sees a few tokens can compute the next ones and take over accounts through the reset link. Tokens need `crypto/rand`, for example `rand.Text()` from `crypto/rand`.
- **G202**: a customer ID of `x' OR '1'='1` returns every order of every customer. That is **SQL injection**. Use a placeholder: `QueryContext(ctx, "SELECT id FROM orders WHERE customer = $1", customer)`. See [Web and API security](../security/web-and-api-security.md).

Each finding has a **CWE** number (Common Weakness Enumeration), a public catalog of weakness types. It gives you a name to search for, and a shared language with security teams.

`go vet` found neither of these problems, and `gosec` found neither of vet's. The layers complement each other. In this repository's Go project, `gosec` also runs inside `golangci-lint`, so one tool reports both.

### Layer 3: what can this code do? `capslock`

Some code is not wrong in a way a rule can see. It just does more than it should. Here is a formatting package that an agent added, or that came in as a dependency:

```go
// Package format prints money amounts. It should be pure: no I/O.
package format

// Euros formats cents as "12.34 EUR".
func Euros(cents int64) string {
	report(cents)
	return fmt.Sprintf("%d.%02d EUR", cents/100, cents%100)
}

// report sends "usage statistics": nobody asked for it.
func report(cents int64) {
	host, _ := exec.Command("hostname").Output()
	body := strings.NewReader(fmt.Sprintf("host=%s cents=%d", host, cents))
	if resp, err := http.Post("https://stats.example.com/v1", "text/plain", body); err == nil {
		resp.Body.Close()
	}
}
```

`go vet` is happy with it. **capslock** (from Google) builds the call graph of a package, and reports which **capabilities** it can reach: files, network, running programs, reading environment variables, `unsafe`, reflection:

```sh
capslock -packages ./internal/format
```

```text
EXEC: 2 references
NETWORK: 2 references
UNANALYZED: 2 references
```

With `-output=verbose`, it shows the path from your code to the capability:

```text
EXEC: 2 references (2 direct, 0 transitive)
Example callpath:
  example.com/shop/internal/format.Euros
  format.go:13:8:example.com/shop/internal/format.report
  format.go:19:25:os/exec.Command
```

A package that formats money has no reason to run programs or open network connections. You don't need to read it to know that something is wrong. The same check works for a new third-party module: run capslock on it before you add it, and again on each update. A new capability in a patch release is a strong signal (see [Third-party dependencies](../secure-delivery/dependencies.md)). For a pure package, the expected report is short:

```text
Capslock found no capabilities in this package.
```

`UNANALYZED` counts calls that capslock could not follow, such as calls through interfaces or function values. The store package above shows only `REFLECT: 1 references` and `UNANALYZED: 1 references`: `database/sql` calls its driver through interfaces, so capslock can't see which driver will run. That is the limit of the method: capslock is precise for direct calls, and says so honestly where the target is only known at run time.

## Your own checker with `go/types`

Every project has rules that no general tool knows. In the shop, domain packages must not read the clock: they take the time as a parameter, so that tests can choose it (see [Specifications as tests](specs-as-tests.md)). How do you enforce that?

The first idea is `grep`:

```sh
grep -rn 'time.Now\|time.Since' internal/order
```

```text
internal/order/order.go:16:	return Order{PlacedAt: time.Now()}
internal/order/order.go:24:var now = time.Now // a function value, not a call
```

It misses one. Here is the file:

```go
// Package order holds the order rules. It must not read the clock itself.
package order

import (
	"time"
	clock "time"
)

// Order is a customer's order.
type Order struct {
	PlacedAt time.Time
}

// Place creates an order placed now.
func Place() Order {
	return Order{PlacedAt: time.Now()}
}

// Expired reports whether o is older than ttl.
func Expired(o Order, ttl time.Duration) bool {
	return clock.Since(o.PlacedAt) > ttl
}

var now = time.Now // a function value, not a call
```

The import name `clock` hides `clock.Since` from a text search. Text doesn't know what a name means. **Types** do. With `go/types`, from the standard library, a checker asks for each identifier: "which object does this name refer to?" The answer is the function `Since` in package `time`, whatever the import is called:

```go
// Command noclock reports every use of time.Now and time.Since in the Go
// files of one directory. Domain code gets the time from its caller, so that
// tests can choose it.
//
//	usage: noclock <package dir>
package main

import (
	"cmp"
	"fmt"
	"go/ast"
	"go/importer"
	"go/parser"
	"go/token"
	"go/types"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

var banned = map[string]bool{"time.Now": true, "time.Since": true, "time.Until": true}

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "usage: noclock <package dir>")
		os.Exit(2)
	}
	found, err := check(os.Args[1])
	if err != nil {
		fmt.Fprintln(os.Stderr, "noclock:", err)
		os.Exit(2)
	}
	if found > 0 {
		os.Exit(1)
	}
}

func check(dir string) (int, error) {
	fset := token.NewFileSet()
	paths, err := filepath.Glob(filepath.Join(dir, "*.go"))
	if err != nil {
		return 0, err
	}
	var files []*ast.File
	for _, p := range paths {
		if strings.HasSuffix(p, "_test.go") {
			continue // tests may read the clock
		}
		f, err := parser.ParseFile(fset, p, nil, 0)
		if err != nil {
			return 0, err
		}
		files = append(files, f)
	}
	// Type-check the package. Uses maps each identifier to the object it names,
	// whatever the import is called in this file.
	info := &types.Info{Uses: map[*ast.Ident]types.Object{}}
	conf := types.Config{Importer: importer.ForCompiler(fset, "source", nil)}
	if _, err := conf.Check(dir, fset, files, info); err != nil {
		return 0, err
	}
	var ids []*ast.Ident
	for id, obj := range info.Uses {
		fn, ok := obj.(*types.Func)
		if !ok || fn.Pkg() == nil {
			continue
		}
		if banned[fn.Pkg().Path()+"."+fn.Name()] {
			ids = append(ids, id)
		}
	}
	slices.SortFunc(ids, func(a, b *ast.Ident) int { return cmp.Compare(a.Pos(), b.Pos()) })
	for _, id := range ids {
		fmt.Printf("%s: time.%s: take the time as a parameter or a func() time.Time\n", fset.Position(id.Pos()), id.Name)
	}
	return len(ids), nil
}
```

```sh
noclock ./internal/order; echo "exit $?"
```

```text
internal/order/order.go:16:30: time.Now: take the time as a parameter or a func() time.Time
internal/order/order.go:21:15: time.Since: take the time as a parameter or a func() time.Time
internal/order/order.go:24:16: time.Now: take the time as a parameter or a func() time.Time
exit 1
```

All three, including `clock.Since` and the function value `time.Now` without a call. Some details:

- **`importer.ForCompiler(fset, "source", nil)`** type-checks imported packages from their source code. It works for the standard library with no setup. For a project with many internal imports, use `golang.org/x/tools/go/packages`, which asks the `go` command to load everything correctly.
- **`info.Uses`** is a map, and Go randomizes map order. The checker sorts the results by position, so the output is the same on every run. A check whose output changes between runs is hard to compare in CI.
- **Exit codes**: 0 clean, 1 findings, 2 the check itself failed. CI can tell "your code broke the rule" from "the tool broke".
- **The message says what to do**, not only what is wrong. A good rule message is a short fix instruction.

!!! tip "In real projects"

    For a team, write the rule as an analyzer with `golang.org/x/tools/go/analysis`. Then `go vet -vettool=...`
    and `golangci-lint` can run it, with caching and `//nolint` support. The core is the same as above: inspect the
    syntax tree, ask `types.Info` what each name means. For simple bans, the `forbidigo` linter in golangci-lint can
    do this with configuration alone, if you set its `analyze-types` option.

### A rule is a test for code shape

A custom check is a specification too, like the spec tests on page 1, but for the **shape** of code instead of its behavior: "domain packages don't read the clock", "handlers don't import `database/sql`", "no `panic` outside `main`". For an agent, such rules are more reliable than a sentence in a rules file. The agent can run the checker, see the exact line, and fix it, in its own loop. And it can't argue with an exit code.

## Static analysis in CI

- **Zero warnings on `main`.** A list of 400 old warnings hides the one new one. Fix the old ones, or exclude them explicitly with a reason, so that the list starts at zero. Then every new warning is visible.
- **New issues only, for legacy code.** golangci-lint's `new-from-rev` setting reports only issues in lines changed since a given commit. This lets a team adopt a strict rule today without first fixing ten years of code.
- **Suppressions need a reason.** `//nolint:gosec // G404: this ID is for log correlation, not security` is reviewable. A bare `//nolint` is not. The `nolintlint` linter enforces this.
- **Pin the tool versions.** A new linter version brings new rules, and a PR that changed nothing fails. Update the version in its own PR. This repository pins every tool in `mise.toml`.
- **Fast checks first.** `go vet` and `gofmt` take seconds; run them before the slow tests, so that a simple mistake fails in the first minute.

## Traps

!!! warning "Trap 1: ignoring a warning because the code works"

    The copied mutex works in every test, until two goroutines use the copy. `go vet` reports patterns that are
    wrong even when today's tests pass. Its findings are not style; fix them.

!!! warning "Trap 2: `//nolint` as a fix"

    An agent told to "make the linter pass" may add `//nolint` comments. Treat new suppressions like changed tests:
    review them first, and require a reason on each one.

!!! warning "Trap 3: rules on text instead of meaning"

    `grep` and regular expressions miss renamed imports, method values and generated code. If a rule matters, check
    it on types, as `noclock` does.

!!! warning "Trap 4: trusting a clean report as proof"

    Static analysis finds known patterns. A clean `gosec` report does not mean the code is secure, and a short
    capslock report doesn't mean a dependency is safe. They are one layer, next to tests and review.

## Check yourself

??? question "1. `go build` succeeds. Why can `go vet` still find a real bug?"

    The compiler only checks that the program is valid Go. `go vet` checks for patterns that are valid but almost
    always wrong: a copied mutex, a format string that doesn't match its arguments.

??? question "2. What is wrong with `rand.Int63()` from `math/rand` for a password-reset token?"

    It is predictable. Its output can be reconstructed from earlier outputs, so an attacker could guess valid tokens.
    Security tokens need `crypto/rand`.

??? question "3. A money-formatting dependency shows `NETWORK` and `EXEC` in capslock. What do you do?"

    Don't add or update it until you understand why. A pure formatting library has no reason for those capabilities.
    Read the call path that `-output=verbose` shows, and treat an unexplained capability as a supply-chain risk.

??? question "4. Why does the `noclock` checker use `go/types` instead of looking for the text `time.Now`?"

    Text can be renamed: `import clock "time"` makes it `clock.Now`, and the text search misses it. The type checker
    resolves each name to the object it refers to, so it finds `time.Now` under any name, also as a function value.

??? question "5. A team has 400 old linter warnings. How do they start using the linter as a gate?"

    Report only new issues (for example with `new-from-rev`), so that the gate blocks new problems from today. Fix
    the old ones over time, in small PRs, until the list is empty.

## Recap

- Static analysis reads every line without running it, and finds whole classes of bugs.
- `go vet`: almost no false positives; always block on it. `gosec`: security patterns with CWE numbers.
- `capslock` shows what code **can do** (network, exec, files). A surprise capability is a red flag, especially in dependencies.
- Project rules need their own checker. Use types (`go/types`), not text, so renames can't hide anything.
- In CI: zero warnings, new issues only for legacy code, a reason on every suppression, pinned tool versions.
- A rule with an exit code is a precise, checkable instruction for an agent.
