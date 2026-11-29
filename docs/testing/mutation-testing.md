# Mutation testing

## Why care?

Coverage tells you which lines ran during the tests. It doesn't tell you whether any test **checked** what those lines did. A test that calls a function and ignores the result gives 100% coverage and catches nothing.

This is not a rare case. Tests written quickly, by people or by agents, often run every branch once with a "typical" value and check the result loosely. The suite is green, the coverage badge says 100%, and a change from `>` to `>=` at the edge of a business rule would pass unnoticed.

**Mutation testing** answers the question that coverage can't: _if this line were wrong, would a test fail?_ It changes the code on purpose, one small change at a time, and runs the tests after each change. A change that no test notices shows a gap in the tests, at an exact line and column.

## The idea: plant a bug, see if the tests find it

1. Take the code and make one small change, called a **mutant**: `<` becomes `<=`, `+` becomes `-`, `&&` becomes `||`.
2. Run the tests.
3. If a test fails, the mutant is **killed**. Good: the tests check this part of the code.
4. If all tests pass, the mutant **survived**. Either the tests are too weak here, or the change makes no difference.
5. Repeat for every place in the code where a change is possible.

The **mutation score** is killed mutants divided by all mutants. It measures how well the tests check the code, not only how much of it they run.

```mermaid
flowchart LR
    SRC[refund.go] -->|change one operator| M1[mutant 1]
    SRC --> M2[mutant 2]
    SRC --> M3[mutant ...]
    M1 --> T{go test}
    M2 --> T
    M3 --> T
    T -->|a test fails| K[killed]
    T -->|all pass| S[SURVIVED:<br/>a gap in the tests]
```

The method rests on an observation called the **coupling effect**: tests that find simple bugs, like one wrong operator, also tend to find the complex bugs that are made of several simple ones. So small mutants are enough.

## Under the hood: a mutation tool in 140 lines

Third-party tools exist for Go (for example Gremlins). Writing a small one shows that there is no magic, and it uses only the standard library. The tool needs four parts:

1. **Parse** each Go file of the package into a syntax tree, with `go/parser`.
2. **Find** every binary expression with an operator that can be swapped, with `ast.Inspect`.
3. **Change** one operator in the tree and **print** the tree back to Go source, with `go/printer`.
4. **Run** `go test` with the changed file, and record whether it failed.

??? term "Binary expression"

    An expression with an operator between two operands: `a < b`, `x + 1`, `ok && done`. "Binary" means "two parts", not binary numbers. In Go's syntax tree it is an `*ast.BinaryExpr`, with the fields `X`, `Op` and `Y`, so a tool can swap `Op` and leave the rest as it is.

Step 4 has a neat solution. The `go` command has an `-overlay` flag: a JSON file that says "when you read this path, read that other file instead". The tool writes the mutant to a temporary file and passes an overlay. The source files on disk are **never changed**, so an interrupted run can't leave a mutant behind in your working tree.

```go
// Command mutate is a small mutation tester: it changes one operator at a time
// in a package's code and checks that the package's tests notice.
//
//	usage: mutate <package dir>
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/printer"
	"go/token"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

// swaps lists, for each operator, the mutants to try.
var swaps = map[token.Token][]token.Token{
	token.LSS:  {token.LEQ}, // <  -> <=
	token.LEQ:  {token.LSS}, // <= -> <
	token.GTR:  {token.GEQ},
	token.GEQ:  {token.GTR},
	token.EQL:  {token.NEQ},
	token.NEQ:  {token.EQL},
	token.ADD:  {token.SUB},
	token.SUB:  {token.ADD},
	token.MUL:  {token.QUO},
	token.QUO:  {token.MUL},
	token.LAND: {token.LOR},
	token.LOR:  {token.LAND},
}

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "usage: mutate <package dir>")
		os.Exit(2)
	}
	if err := run(os.Args[1]); err != nil {
		fmt.Fprintln(os.Stderr, "mutate:", err)
		os.Exit(1)
	}
}

func run(dir string) error {
	dir, err := filepath.Abs(dir)
	if err != nil {
		return err
	}
	if out, err := goTest(dir, ""); err != nil {
		return fmt.Errorf("tests fail before any mutation:\n%s", out)
	}
	tmp, err := os.MkdirTemp("", "mutate")
	if err != nil {
		return err
	}
	defer os.RemoveAll(tmp)

	files, _ := filepath.Glob(filepath.Join(dir, "*.go"))
	var killed, total int
	for _, path := range files {
		if strings.HasSuffix(path, "_test.go") {
			continue
		}
		fset := token.NewFileSet()
		file, err := parser.ParseFile(fset, path, nil, parser.ParseComments)
		if err != nil {
			return err
		}
		var exprs []*ast.BinaryExpr
		ast.Inspect(file, func(n ast.Node) bool {
			if e, ok := n.(*ast.BinaryExpr); ok && swaps[e.Op] != nil {
				exprs = append(exprs, e)
			}
			return true
		})
		for _, e := range exprs {
			orig := e.Op
			for _, op := range swaps[orig] {
				e.Op = op // change the tree, print it, put the operator back
				var buf bytes.Buffer
				err := printer.Fprint(&buf, fset, file)
				e.Op = orig
				if err != nil {
					return err
				}
				overlay, err := writeOverlay(tmp, path, buf.Bytes())
				if err != nil {
					return err
				}
				total++
				pos := fset.Position(e.OpPos)
				where := fmt.Sprintf("%s:%d:%d", filepath.Base(pos.Filename), pos.Line, pos.Column)
				if _, err := goTest(dir, overlay); err != nil {
					killed++
					fmt.Printf("killed    %-16s %s -> %s\n", where, orig, op)
				} else {
					fmt.Printf("SURVIVED  %-16s %s -> %s\n", where, orig, op)
				}
			}
		}
	}
	fmt.Printf("mutation score: %d/%d killed (%.0f%%)\n", killed, total, 100*float64(killed)/float64(total))
	return nil
}

// writeOverlay saves the mutated source and an overlay file that tells the go
// command to read it in place of path. The real file is never changed.
func writeOverlay(tmp, path string, src []byte) (string, error) {
	mutant := filepath.Join(tmp, "mutant.go")
	if err := os.WriteFile(mutant, src, 0o600); err != nil {
		return "", err
	}
	data, err := json.Marshal(map[string]map[string]string{"Replace": {path: mutant}})
	if err != nil {
		return "", err
	}
	overlay := filepath.Join(tmp, "overlay.json")
	return overlay, os.WriteFile(overlay, data, 0o600)
}

// goTest runs the package's tests. A mutant that loops forever counts as killed.
func goTest(dir, overlay string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	args := []string{"test", "-count=1", "-failfast"}
	if overlay != "" {
		args = append(args, "-overlay", overlay)
	}
	cmd := exec.CommandContext(ctx, "go", append(args, ".")...)
	cmd.Dir = dir
	return cmd.CombinedOutput()
}
```

Some details that matter:

- **The tests must pass first.** If they already fail, every mutant looks "killed", and the score means nothing.
- **`-count=1`** turns off the test cache, so every mutant really runs the tests.
- **`-failfast`** stops at the first failing test. One failure is enough to kill a mutant, and it saves time.
- **A timeout.** Some mutants create endless loops (`i++` → `i--` in a loop condition). A mutant that hangs is caught by the tests, in a sense, so it counts as killed.
- **The tree is changed and changed back.** `e.Op = op`, print, `e.Op = orig`. One parse per file is enough for all its mutants.

## Try it: 100% coverage, 62% mutation score

Take the refund code from [Specifications as tests](specs-as-tests.md), with a test suite of the common kind: one case per branch, so that every line runs.

```go title="internal/refund/refund_test.go"
// One case per branch: every line runs.
func TestAmount(t *testing.T) {
	delivered := time.Date(2026, 3, 1, 10, 0, 0, 0, time.UTC)
	day := 24 * time.Hour
	req := func(amount refund.Cents, after time.Duration) refund.Request {
		return refund.Request{Paid: 5000, Amount: amount, DeliveredAt: delivered, RequestedAt: delivered.Add(after)}
	}
	if got, _ := refund.Amount(req(5000, day)); got != 5000 {
		t.Errorf("day 1: got %d, want 5000", got)
	}
	if got, _ := refund.Amount(req(5000, 20*day)); got != 4500 {
		t.Errorf("day 20: got %d, want 4500", got)
	}
	if _, err := refund.Amount(req(5000, 40*day)); !errors.Is(err, refund.ErrWindowClosed) {
		t.Errorf("day 40: err = %v, want ErrWindowClosed", err)
	}
	if _, err := refund.Amount(req(0, day)); !errors.Is(err, refund.ErrInvalid) {
		t.Errorf("zero amount: err = %v, want ErrInvalid", err)
	}
}
```

```sh
go test -cover ./...
```

```text
ok  	example.com/shop/internal/refund	0.003s	coverage: 100.0% of statements
```

Perfect coverage. Now the mutation tool:

```sh
mutate ./internal/refund
```

```text
killed    refund.go:10:16  * -> /
killed    refund.go:32:14  <= -> <
SURVIVED  refund.go:36:9   > -> >=
killed    refund.go:36:13  * -> /
SURVIVED  refund.go:39:20  - -> +
SURVIVED  refund.go:41:9   > -> >=
killed    refund.go:41:13  * -> /
killed    refund.go:42:20  / -> *
mutation score: 5/8 killed (62%)
```

Three mutants survived. Each one points at a line, and each one is a real bug that this suite would let through:

```go
36	if age > 30*day {                      // > -> >= survived
37		return 0, ErrWindowClosed
38	}
39	left := max(r.Paid-r.Refunded, 0)      // - -> + survived
40	amount := min(r.Amount, left)
41	if age > 14*day {                      // > -> >= survived
42		amount -= amount / 10
43	}
```

- **Line 36, `>` → `>=`**: a request at exactly 30 days would be refused. The suite tests day 20 and day 40, never day 30. This is rule R2's edge.
- **Line 41, `>` → `>=`**: at exactly 14 days, the customer would pay the fee. Rule R1's edge, again untested.
- **Line 39, `-` → `+`**: `Paid + Refunded` instead of `Paid - Refunded`. Every test has `Refunded: 0`, where plus and minus give the same result. Earlier partial refunds (rule R4) are never tested.

Now the same code with the spec suite from the previous page, which has a case on each side of every edge, and three R4 cases:

```text
killed    refund.go:10:16  * -> /
killed    refund.go:32:14  <= -> <
killed    refund.go:36:9   > -> >=
killed    refund.go:36:13  * -> /
killed    refund.go:39:20  - -> +
killed    refund.go:41:9   > -> >=
killed    refund.go:41:13  * -> /
killed    refund.go:42:20  / -> *
mutation score: 8/8 killed (100%)
```

The whole run took 2.2 seconds: eight mutants, each a normal `go test` of one small package.

## Reading the results

A surviving mutant is a question, not automatically a bug in the tests. There are three possible answers:

1. **A missing test.** The usual case, as above. Add the case that kills it, often an edge.
2. **An equivalent mutant.** The change makes no difference in behavior. Example: in `for i := 0; i < len(s); i++`, changing `<` to `!=` gives the same loop. No test can kill it. Mark it as accepted, and move on.
3. **Dead or unneeded code.** No test can tell the difference because the code does nothing useful. Delete it.

Use the score to find gaps, not as a hard target. A goal like "mutation score ≥ 80% on changed code" is reasonable. A goal like "100% everywhere" makes people write tests for equivalent mutants, which can't exist.

## Mutation testing in CI

Mutation testing is expensive: one full test run per mutant. A package with 300 mutants and a 2-second test suite takes 10 minutes. Ways to keep it practical:

- **Only mutate changed lines.** Take the line numbers from `git diff -U0 origin/main...HEAD` (the [quality gates](quality-gates.md#diff-coverage-test-the-change-not-the-code-base) page shows how to parse them), and skip mutants elsewhere. A typical PR then has 10 to 30 mutants.
- **Only run the tests of the mutated package.** The tool above already does this.
- **Run the full mutation run on a schedule**, nightly or weekly, and track the score per package over time.
- **Report, then gate.** Start by posting the surviving mutants as a PR comment. Make it a required check only when the team trusts the results.

### Why it matters more with AI-written tests

When an agent writes both the code and the tests, coverage is usually high, because the agent runs every branch. Mutation testing measures what coverage can't: whether those tests would fail when the code is wrong. A surviving mutant is concrete feedback that you can hand straight back to the agent: "`refund.go:36:9`, `>` → `>=` survives. Add the test case that kills it." That is a precise task with a precise success condition, which is what agents do best.

## Traps

!!! warning "Trap 1: tests that fail before mutation"

    A flaky or broken test kills every mutant, and the score is 100%. Always run the clean suite first, and abort
    if it fails, as the tool above does.

!!! warning "Trap 2: chasing equivalent mutants"

    Some survivors can't be killed, because the change does not change behavior. Recognize them, record them, and
    don't bend the code or the tests to kill them.

!!! warning "Trap 3: mutating generated or trivial code"

    Generated code (protobuf, mocks), logging lines and `String()` methods produce many mutants of little value.
    Exclude them, or the real findings drown.

!!! warning "Trap 4: a timeout that is too short"

    A slow test that hits the timeout counts as killed, even if the mutant was harmless. Set the timeout to several
    times the normal test time.

## Check yourself

??? question "1. The suite has 100% coverage. Why can mutants still survive?"

    Coverage only means that the line ran. A mutant survives when no test checks the result in a way that the change
    affects: no case on the edge, or a value (like `Refunded: 0`) for which the mutant gives the same result.

??? question "2. Why does the tool use `go test -overlay` instead of writing the mutant into the source file?"

    The real files are never changed. An interrupted run (Ctrl-C, crash, timeout) can't leave a mutant in the working
    tree, and runs on several packages can't overwrite each other's files.

??? question "3. Which test kills the mutant `age > 30*day` → `age >= 30*day`?"

    A request at exactly 30 days. The original code allows it (with the fee), the mutant refuses it. That is the
    spec case `R2 exactly 30 days`.

??? question "4. What is an equivalent mutant, and what do you do with one?"

    A change that does not change the program's behavior, such as `i < len(s)` to `i != len(s)` in a loop that only
    counts up. No test can kill it. Record it as accepted and ignore it.

??? question "5. How do you keep mutation testing fast enough for pull requests?"

    Mutate only the changed lines, run only the affected package's tests with `-failfast`, and run the full mutation
    analysis on a schedule.

## Recap

- Coverage says which code ran. Mutation testing says whether the tests would notice if it were wrong.
- A mutant is one small change. Killed means a test failed. Survived means a gap, an equivalent mutant, or dead code.
- A working mutation tool in Go needs only `go/parser`, `go/ast`, `go/printer` and `go test -overlay`.
- 100% coverage and 62% mutation score: the survivors point exactly at the missing edge cases.
- In CI, mutate only the changed lines. Run the full analysis on a schedule.
- Surviving mutants are precise tasks for an agent: "add the test that kills this one".
