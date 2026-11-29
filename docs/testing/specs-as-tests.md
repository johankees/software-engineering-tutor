# Specifications as tests

## Why care?

Ask a coding agent to "add refunds to the shop". It writes the code and the tests, and reports that all tests pass. What did those tests check? They checked what the agent decided refunds should do. If it decided that the restocking fee is rounded up, the test says "rounded up", and it passes. Nobody wrote down that the business wanted "rounded down".

This is the central problem of AI-written code: **a test written after the code, by the same author, tests the code against itself.** It catches crashes and typos. It can't catch a wrong rule, because the wrong rule is in both places.

The fix is old, and it matters more now: write the specification first, **as tests**, and let people approve it. The code, written by a human or an agent, must then make those tests pass without changing them. The tests become a contract between the person who knows what is correct and the one who writes the code.

## The idea: the spec is the test

A **specification** (spec) says what the software must do. Usually it is prose in a ticket: "Customers can return items within 14 days for a full refund." Prose is easy to read and easy to misread. Is day 14 included? 14 calendar days, or 14 × 24 hours? In which time zone?

An **executable specification** says the same thing as a test. It has three parts:

1. **Rules** in plain language, each with a short ID: `R1 Within 14 days of delivery, the full amount is refunded.`
2. **Examples** for each rule, including the edges: exactly 14 days, one second after.
3. **Invariants**: statements that must hold for every input, not only for the examples. "The refund is never more than what is left to refund."

Writing the examples forces the questions out early. "Exactly 14 days: full refund or not?" is a question for the product owner, and it is cheap to answer before the code exists. After the release, it is an incident.

??? term "Product owner"

    The person who decides what a product should do and in what order features are built. They speak for the customers and the business, so they are the one who answers "what is correct?" for a rule like the refund policy. The title comes from Scrum; other teams say product manager.

```mermaid
flowchart LR
    PO[Product owner] -->|rules in prose| SPEC[spec_test.go<br/>rules, examples, invariants]
    DEV[Developer] -->|edges and questions| SPEC
    SPEC -->|reviewed and merged first| AG[Agent or developer<br/>writes the code]
    AG -->|tests pass,<br/>spec unchanged| CI[CI]
```

This is **test-driven development** (TDD) at the level of business rules, sometimes called **acceptance test-driven development** (ATDD). The difference to classic TDD is who owns the tests: the spec tests belong to the people who define correctness, not to the people who write the code.

## Under the hood: a spec file

Here is the refund policy of the shop, as a Go test. The comment at the top is the policy text, as the product owner approved it. Each test case names the rule it proves.

```go
// internal/refund/spec_test.go
package refund_test

import (
	"errors"
	"testing"
	"time"

	"example.com/shop/internal/refund"
)

// The refund policy, version 3 (approved 2026-11-02). Each case names the rule it proves.
//
//	R1 Within 14 days of delivery (14 × 24 h, inclusive), the full amount is refunded.
//	R2 After 14 days, up to 30 days (inclusive), a 10% restocking fee is kept.
//	   The fee is rounded down to the cent: rounding favors the customer.
//	R3 After 30 days, nothing is refunded: ErrWindowClosed.
//	R4 The total refunded for one order never exceeds what was paid.
//	R5 A request for zero or less is invalid.
func TestRefundPolicy(t *testing.T) {
	delivered := time.Date(2026, 3, 1, 10, 0, 0, 0, time.UTC)
	day := 24 * time.Hour

	tests := []struct {
		rule    string
		paid    refund.Cents
		before  refund.Cents
		amount  refund.Cents
		after   time.Duration // time from delivery to request
		want    refund.Cents
		wantErr error
	}{
		{rule: "R1 same day", paid: 5000, amount: 5000, after: time.Hour, want: 5000},
		{rule: "R1 exactly 14 days", paid: 5000, amount: 5000, after: 14 * day, want: 5000},
		{rule: "R2 first second after day 14", paid: 5000, amount: 5000, after: 14*day + time.Second, want: 4500},
		{rule: "R2 fee rounds down", paid: 999, amount: 999, after: 20 * day, want: 900},
		{rule: "R2 exactly 30 days", paid: 5000, amount: 5000, after: 30 * day, want: 4500},
		{rule: "R3 day 31", paid: 5000, amount: 5000, after: 30*day + time.Second, wantErr: refund.ErrWindowClosed},
		{rule: "R4 partial, then the rest", paid: 5000, before: 3000, amount: 2000, after: day, want: 2000},
		{rule: "R4 capped at what is left", paid: 5000, before: 3000, amount: 5000, after: day, want: 2000},
		{rule: "R4 nothing left", paid: 5000, before: 5000, amount: 100, after: day, want: 0},
		{rule: "R5 zero amount", paid: 5000, amount: 0, after: day, wantErr: refund.ErrInvalid},
	}
	for _, tt := range tests {
		t.Run(tt.rule, func(t *testing.T) {
			got, err := refund.Amount(refund.Request{
				Paid: tt.paid, Refunded: tt.before, Amount: tt.amount,
				DeliveredAt: delivered, RequestedAt: delivered.Add(tt.after),
			})
			if !errors.Is(err, tt.wantErr) {
				t.Fatalf("err = %v, want %v", err, tt.wantErr)
			}
			if got != tt.want {
				t.Errorf("Amount() = %d, want %d", got, tt.want)
			}
		})
	}
}
```

Some choices in this file are deliberate:

- **Amounts are integer cents** (`type Cents int64`). The fee case `999 → 900` only has one right answer with integers: 10% of 999 is 99.9, rounded down to 99, so the customer gets 900. With `float64`, the answer depends on rounding details nobody specified.
- **Time is a parameter.** The test builds `RequestedAt` from a fixed `delivered` date. Nothing reads the real clock, so "exactly 14 days" is exactly 14 days on every run. (Page 4 shows how to enforce this with a [static check](static-analysis.md#your-own-checker-with-gotypes).)
- **Each edge has two cases**, one on each side: `exactly 14 days` and `first second after day 14`. A rule without its edges is not specified.
- **The case names start with the rule ID.** When `R2 fee rounds down` fails, everyone knows which sentence of the policy is broken, and `go test -run 'TestRefundPolicy/R2'` runs only that rule.
- **The package API is part of the spec.** `refund.Amount`, `refund.Request`, `refund.ErrWindowClosed`: the spec defines the names the code must provide. A stub with these names makes the spec compile.

### Red first

The spec is merged together with a stub that compiles and does nothing:

```go
// Amount returns how much to refund for r.
func Amount(r Request) (Cents, error) {
	return 0, errors.New("not implemented")
}
```

Every rule fails, and each failure names its rule:

```sh
go test ./...
```

```text
--- FAIL: TestRefundPolicy (0.00s)
    --- FAIL: TestRefundPolicy/R1_same_day (0.00s)
        spec_test.go:50: err = not implemented, want <nil>
    --- FAIL: TestRefundPolicy/R1_exactly_14_days (0.00s)
        spec_test.go:50: err = not implemented, want <nil>
    ...
    --- FAIL: TestRefundPolicy/R5_zero_amount (0.00s)
        spec_test.go:50: err = not implemented, want invalid refund request
FAIL
FAIL	example.com/shop/internal/refund	0.003s
```

A spec test that passes before the code exists proves nothing. Seeing it fail first shows that it is connected to the code it is meant to check.

### Then the code

Now the task for the agent (or the developer) is precise: "Implement `refund.Amount` so that `go test ./internal/refund/` passes. Do not change `spec_test.go`." Here is an implementation that a careful agent could well write:

```go
func Amount(r Request) (Cents, error) {
	if r.Amount <= 0 {
		return 0, fmt.Errorf("amount %d: %w", r.Amount, ErrInvalid)
	}
	age := r.RequestedAt.Sub(r.DeliveredAt)
	if age > 30*day {
		return 0, ErrWindowClosed
	}
	amount := min(r.Amount, r.Paid-r.Refunded)
	if age > 14*day {
		amount -= amount / 10 // keep a 10% fee, rounded down
	}
	return amount, nil
}
```

```sh
go test -v ./...
```

```text
--- PASS: TestRefundPolicy (0.00s)
    --- PASS: TestRefundPolicy/R1_same_day (0.00s)
    --- PASS: TestRefundPolicy/R1_exactly_14_days (0.00s)
    --- PASS: TestRefundPolicy/R2_first_second_after_day_14 (0.00s)
    --- PASS: TestRefundPolicy/R2_fee_rounds_down (0.00s)
    --- PASS: TestRefundPolicy/R2_exactly_30_days (0.00s)
    --- PASS: TestRefundPolicy/R3_day_31 (0.00s)
    --- PASS: TestRefundPolicy/R4_partial,_then_the_rest (0.00s)
    --- PASS: TestRefundPolicy/R4_capped_at_what_is_left (0.00s)
    --- PASS: TestRefundPolicy/R4_nothing_left (0.00s)
    --- PASS: TestRefundPolicy/R5_zero_amount (0.00s)
PASS
ok  	example.com/shop/internal/refund	0.003s
```

All ten examples pass. The code is short and reads well. It still has a bug.

### Examples are not enough: add the invariant

Rule R4 says "the total refunded never exceeds what was paid". The examples check three cases of R4. But a rule is a statement about **every** input. Data in production is not clean. A refund may be recorded twice, so that `Refunded` is greater than `Paid`. What does the code do then?

An **invariant test** checks the rule for many generated inputs. This one uses a seeded random generator from `math/rand/v2`, so every run tries the same 10,000 requests:

```go
// internal/refund/invariant_test.go

// R4 for any input, not only the examples: 0 <= refund <= what is left.
func TestRefundStaysWithinWhatIsLeft(t *testing.T) {
	rng := rand.New(rand.NewPCG(1, 2)) // fixed seed: the same inputs on every run
	delivered := time.Date(2026, 3, 1, 10, 0, 0, 0, time.UTC)
	for range 10_000 {
		r := refund.Request{
			Paid:        refund.Cents(rng.Int64N(100_000)),
			Refunded:    refund.Cents(rng.Int64N(100_000)),
			Amount:      refund.Cents(rng.Int64N(100_000)),
			DeliveredAt: delivered,
			RequestedAt: delivered.Add(time.Duration(rng.Int64N(int64(40 * 24 * time.Hour)))),
		}
		got, err := refund.Amount(r)
		if err != nil {
			continue
		}
		left := max(r.Paid-r.Refunded, 0)
		if got < 0 || got > left {
			t.Fatalf("Amount(%+v) = %d, want 0..%d", r, got, left)
		}
	}
}
```

```text
--- FAIL: TestRefundStaysWithinWhatIsLeft (0.00s)
    invariant_test.go:29: Amount({Paid:13279 Refunded:18373 Amount:66191 DeliveredAt:2026-03-01 10:00:00 +0000 UTC RequestedAt:2026-03-19 04:59:50.680585799 +0000 UTC}) = -4585, want 0..0
FAIL
```

A **negative refund**: the shop would take 45.85 euros from the customer. `r.Paid-r.Refunded` is `-5094`, `min` keeps it, and the fee code turns it into `-4585`. The example `R4 nothing left` used `Refunded == Paid`, where the difference is exactly zero, so it could not see this.

The fix is one line, and the invariant test then passes:

```go
left := max(r.Paid-r.Refunded, 0) // Refunded > Paid happens with bad data
amount := min(r.Amount, left)
```

Should the code reject `Refunded > Paid` with an error instead? Maybe. That is a question for the product owner, and the invariant test made it visible. The answer becomes a new rule with its own examples. The [next page](properties-and-fuzzing.md) goes much deeper into invariants, which are also called **properties**.

## Protecting the spec

A spec test only works as a contract if the code author can't quietly change it. With AI agents this is not a theoretical risk. "Make the tests pass" has two solutions, and changing the test is often the shorter one (see [Reviewing AI-written code](../ai-engineering/reviewing-ai-code.md#test-integrity)). Make the spec hard to change by accident, and easy to see when it changes on purpose:

- **Separate files.** Spec tests live in `spec_test.go` (or a `spec/` folder). Other tests, written with the code, live in normal `_test.go` files and may change freely.
- **Merge the spec first,** in its own pull request, with the stub. The code PR then must not touch `spec_test.go`. A reviewer sees at once if it does.
- **Code owners.** A line in `.github/CODEOWNERS` makes the spec owner a required reviewer for those files, when the ruleset requires code-owner review:

  ```text
  # The refund policy: product owner and the team lead review every change.
  /internal/refund/spec_test.go   @acme/payments-product @acme/payments-lead
  ```

- **Tell the agent, and check it.** The project rules file (see [Prompting for code](../ai-engineering/prompting-for-code.md#under-the-hood-project-rules-files)) says "never edit `spec_test.go`". A CI step fails the PR if it does anyway, unless a person adds a label such as `spec-change`. The rule is the request; the check is the enforcement.

  ```sh
  # ci/spec-unchanged.sh: fail when a PR changes a spec file without the label.
  if git diff --name-only origin/main...HEAD | grep -q 'spec_test\.go$' &&
    ! printf '%s' "$PR_LABELS" | grep -qw spec-change; then
    echo "This PR changes a spec test. Add the 'spec-change' label after review." >&2
    exit 1
  fi
  ```

The spec still changes. Policies change, and specs have bugs. The point is that a spec change is a **decision by the right person**, recorded in a pull request, and not a side effect of making a build green.

## Specs for an agent: what to put in the task

A spec test is also the best prompt. Compare two tasks for an agent:

- "Add refunds. 14 days full, then a fee, max 30 days."
- "Implement `refund.Amount` in `internal/refund/refund.go`. The spec is `internal/refund/spec_test.go`: make it pass, don't change it. Use integer cents. Don't read the clock. Run `go test -race ./internal/refund/` and `go vet ./...` before you finish."

The second task leaves almost nothing to guess. It names the file, the success condition, the constraints and the checks. The agent can run the success condition itself, in its own loop, and stop when it is green (see [Coding agents](../ai-engineering/coding-agents.md#the-idea-an-agent-is-a-loop)). Work that was hours of back-and-forth becomes a single run.

## Try it

1. Copy `spec_test.go`, the stub and the invariant test into a new module. Run `go test` and see every rule fail.
2. Write `Amount` yourself, or ask an agent with the precise task above. Watch whether it tries to change the spec.
3. Add rule `R6 Sale items can only be returned within 14 days` with a `Sale bool` field. Write the two edge examples first, see them fail, then change the code.
4. Run `go test -run 'TestRefundPolicy/R2' -v` to run one rule.

## Traps

!!! warning "Trap 1: the agent writes the spec too"

    If the same agent writes the spec tests and the code in one task, you are back to testing the code against
    itself. Let the agent _draft_ the spec if you want, but review it and merge it before the code exists.

!!! warning "Trap 2: examples without edges"

    "Day 3: full refund, day 20: fee, day 40: closed" passes with `<` or `<=` at every boundary. Every rule with a
    limit needs a case exactly on the limit and a case just past it.

!!! warning "Trap 3: specs that test the implementation"

    A spec that checks which repository method was called, or the SQL text, breaks with every refactoring and
    says nothing about the business rule. Specs check results: amounts, errors, states.

!!! warning "Trap 4: prose and test disagree"

    The policy text says "14 days" and the test uses 14 calendar days in local time. Keep the prose in the test
    file, next to the cases, and change both in the same commit.

## Check yourself

??? question "1. Why is a test written by the same author after the code weaker than a spec test written first?"

    It checks the code against the author's own understanding. A wrong rule is in both the code and the test, so the
    test passes. A spec written first, by or with the person who owns the rule, is an independent check.

??? question "2. The rule says 'within 14 days'. Which test cases do you write for it?"

    One exactly on the limit (14 × 24 h: inclusive or not, the spec must say), one just after it (14 days plus 1 second),
    and one clearly inside. Plus the question "in which time zone, and from which event?" for the product owner.

??? question "3. All ten examples pass, the invariant test fails. Is the spec wrong or the code?"

    The code: it returns a negative refund, which breaks R4 for an input the examples didn't cover. The examples were
    not wrong, only incomplete. Invariants cover the inputs nobody wrote down.

??? question "4. A spec rule needs to change. What is the right process?"

    A pull request that changes the prose and the cases together, reviewed by the spec owner (code owners), and
    labelled so the CI check allows it. Then the code change, in its own PR.

??? question "5. Under R2 with an earlier partial refund (paid 5000, refunded 3000, asks 2000, day 20), is the fee 200 or 500?"

    The spec doesn't say. The code computes 10% of what is refunded now (200). Both readings are reasonable. That is
    exactly the kind of question a spec example should settle: write the case, ask the product owner, record the
    answer as a rule.

## Recap

- A test written after the code, by its author, tests the code against itself. Write the spec first.
- An executable spec has rules with IDs, examples with both sides of every edge, and invariants for all inputs.
- Merge the spec with a compiling stub, see it fail, then write the code.
- Examples catch the cases you thought of. Invariants catch the rest.
- Protect spec files: separate files, code owners, a CI check, and an explicit label for changes.
- For an agent, the spec test is the most precise task description you can write.
