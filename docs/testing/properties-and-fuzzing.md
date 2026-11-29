# Properties and fuzzing

## Why care?

An example test checks one input: `Split(100, 3)` must be `[33 33 34]`. You choose the inputs, so you test the cases you thought of. The bugs that reach production are usually in the cases you didn't think of: zero, negative numbers, one item, a million items, an amount that doesn't divide evenly, bytes that are not valid UTF-8.

A **property** is a statement that must be true for **every** input: "the parts always add up to the total". A property test generates many inputs, often thousands, and checks the statement for each. It finds inputs no person would write down, and it reports them in a form that is easy to read.

This matters more with AI-written code. An agent tends to write the examples that match its implementation. A property doesn't care how the code works. It only says what must be true, so it is a much more independent check.

The [Testing](../go/testing.md#fuzzing-generated-inputs-find-edge-cases) page in the Go chapter shows the basics of `go test -fuzz`. This page shows how to find good properties, how to write property tests with only the standard library, and how to use a slow, simple implementation as a reference.

## The idea: say what is true, not what the answer is

An example says "for this input, this output". A property says "for any input, the output has this shape". Some patterns come back again and again:

| Pattern         | The property                                                    | Example                                              |
| --------------- | --------------------------------------------------------------- | ---------------------------------------------------- |
| **Invariant**   | something is always true about the output                       | parts add up to the total; a sorted list is in order |
| **Round trip**  | encode, then decode, gives back the input                       | `Parse(Format(x)) == x`; JSON marshal and unmarshal  |
| **Reference**   | a fast version agrees with a slow, obviously correct one        | an optimized `Split` versus handing out cent by cent |
| **Metamorphic** | a known change to the input causes a known change to the output | `n` more cents means one more cent in each part      |
| **Idempotence** | doing it twice is the same as doing it once                     | `Normalize(Normalize(s)) == Normalize(s)`            |
| **Never fails** | no input makes it panic, hang or return garbage                 | any request body gives a 4xx, never a 500            |

The last three are useful when you can't compute the right answer at all. A search engine has no "right" result list for a query. But adding a filter must never **add** results: that is a metamorphic property, and it is easy to check.

## Under the hood: a property test from scratch

The shop spreads an order discount over the order lines. `money.Split(total, n)` divides an amount into `n` parts. The first version uses floating point:

```go
// Split divides total into n parts that differ by at most one cent,
// for example to spread a discount over the lines of an order.
func Split(total Cents, n int) []Cents {
	share := Cents(math.Round(float64(total) / float64(n)))
	parts := make([]Cents, n)
	for i := range parts {
		parts[i] = share
	}
	parts[n-1] = total - share*Cents(n-1) // the last part takes the rest
	return parts
}
```

Four examples, and they all pass:

```go
{100, 4, []money.Cents{25, 25, 25, 25}},
{100, 3, []money.Cents{33, 33, 34}},
{1, 1, []money.Cents{1}},
{0, 2, []money.Cents{0, 0}},
```

```text
ok  	example.com/shop/internal/money	0.002s
```

### Step 1: write the properties as a function

The doc comment of `Split` already contains its properties. Written as code, they become one function that returns what is wrong, or `""`:

```go
// splitProblem returns "" when Split(total, n) has every property, or what is wrong.
func splitProblem(total money.Cents, n int) string {
	parts := money.Split(total, n)
	if len(parts) != n {
		return fmt.Sprintf("%d parts, want %d", len(parts), n)
	}
	var sum money.Cents
	for _, p := range parts {
		sum += p
	}
	if sum != total {
		return fmt.Sprintf("parts add up to %d, want %d", sum, total)
	}
	if gap := slices.Max(parts) - slices.Min(parts); gap > 1 {
		return fmt.Sprintf("parts %v differ by %d cents, want at most 1", parts, gap)
	}
	return ""
}
```

### Step 2: generate inputs, with a seed you can replay

The inputs come from `math/rand/v2`. The test takes a **seed** from a flag. With no flag, it picks a random seed, so each run explores new inputs. When it fails, it prints the seed, so you can run exactly the same inputs again:

```go title="internal/money/property_test.go"
var seed = flag.Uint64("seed", 0, "seed for property tests (0 = random)")

func TestSplitProperties(t *testing.T) {
	s := *seed
	if s == 0 {
		s = rand.Uint64()
	}
	rng := rand.New(rand.NewPCG(s, 0))
	for range 10_000 {
		total, n := money.Cents(rng.Int64N(1_000_000)), 1+rng.IntN(50)
		if problem := splitProblem(total, n); problem != "" {
			st, sn := shrink(total, n)
			t.Fatalf("Split(%d, %d): %s\nshrunk to Split(%d, %d): %s\nre-run: go test -run %s -seed %d",
				total, n, problem, st, sn, splitProblem(st, sn), t.Name(), s)
		}
	}
}
```

`rand.NewPCG` is a small, fast generator with a fixed, documented algorithm. The same seed gives the same numbers on every machine. Never use the global `rand` functions in tests for this: they are seeded randomly, and you can't replay them.

### Step 3: shrink the failing input

A random failing input is often big and hard to read. **Shrinking** means trying smaller inputs that still fail, until no smaller one fails. Property-testing libraries do this for you. For two numbers, a few lines are enough:

```go
// shrink makes a failing input smaller while it still fails, so the report is easy to read.
func shrink(total money.Cents, n int) (money.Cents, int) {
	for changed := true; changed; {
		changed = false
		for _, c := range []struct {
			total money.Cents
			n     int
		}{{total / 2, n}, {total - 1, n}, {total, n - 1}} {
			if c.total >= 0 && c.n >= 1 && splitProblem(c.total, c.n) != "" {
				total, n, changed = c.total, c.n, true
				break
			}
		}
	}
	return total, n
}
```

### Step 4: run it

```sh
go test ./internal/money/
```

```text
--- FAIL: TestSplitProperties (0.00s)
    property_test.go:61: Split(218883, 45): parts [4864 4864 4864 ... 4864 4867] differ by 3 cents, want at most 1
        shrunk to Split(2, 4): parts [1 1 1 -1] differ by 2 cents, want at most 1
        re-run: go test -run TestSplitProperties -seed 5530337176820771878
FAIL
```

(The 45 parts are shortened here.) The random input is hard to think about. The shrunk one is clear at once: two cents over four lines gives `[1 1 1 -1]`. `2 / 4 = 0.5`, `math.Round` rounds half away from zero to `1`, three lines get one cent each, and the last line gets **minus one cent**. An order line with a negative discount is a price increase.

A second run picks another seed, finds another random input, and shrinks it to the same small case:

```text
    property_test.go:61: Split(699601, 27): parts [25911 25911 ... 25915] differ by 4 cents, want at most 1
        shrunk to Split(2, 4): parts [1 1 1 -1] differ by 2 cents, want at most 1
        re-run: go test -run TestSplitProperties -seed 5183653864194427151
```

And the printed command replays the first one exactly:

```sh
go test ./internal/money -run TestSplitProperties -seed 5530337176820771878
```

```text
        shrunk to Split(2, 4): parts [1 1 1 -1] differ by 2 cents, want at most 1
```

The fix is to stop using floats for money. Integer division gives the base share, and the remainder gives the number of parts that get one extra cent:

```go
// Split divides total into n parts that differ by at most one cent,
// for example to spread a discount over the lines of an order.
// The last parts get the extra cents. Split panics if n < 1.
func Split(total Cents, n int) []Cents {
	if n < 1 {
		panic("money.Split: n must be at least 1")
	}
	q, r := total/Cents(n), total%Cents(n) // integer division: no floats, no rounding
	step := Cents(1)
	if r < 0 { // Go's % keeps the sign of total: -100 / 3 = -33, rest -1
		r, step = -r, -1
	}
	parts := make([]Cents, n)
	for i := range parts {
		parts[i] = q
		if i >= n-int(r) {
			parts[i] += step
		}
	}
	return parts
}
```

!!! note "What about `testing/quick`?"

    The standard library has a package `testing/quick` with a `quick.Check` function that generates inputs by
    reflection. It works, but it is **frozen**: the Go team accepts no new features for it. It has no shrinking, and
    its generators are hard to control (a random `int64` is almost never small). The few lines above give you control
    over the inputs and a readable report. Third-party libraries such as `pgregory.net/rapid` add automatic shrinking
    for any type, if you need much more.

## Fuzzing: let coverage choose the inputs

A property test picks inputs at random. A **fuzzer** picks them with feedback. Go's fuzzer adds a small counter to every branch of your code. When an input reaches a branch that no input reached before, the fuzzer keeps it in its **corpus**, and creates new inputs by changing it. So it moves step by step into the corners of the code. It is much better than random choice at finding the one input that takes an unusual path.

A fuzz test is a property test whose inputs come from the fuzzer. Go's fuzzer supports arguments of basic types (`int64`, `uint8`, `string`, `[]byte`, and so on), so `Split`'s two arguments can be fuzzed directly.

### A reference implementation as the oracle

The properties above (sum, count, gap) don't say **which** parts get the extra cents. For that, a **reference implementation** helps: a second version that is too slow for production but so simple that it is obviously right. It hands out one cent at a time:

```go
// splitSlow is the reference: hand out one cent at a time, from the last part
// backwards. Too slow for production, too simple to be wrong.
func splitSlow(total money.Cents, n int) []money.Cents {
	parts := make([]money.Cents, n)
	step, left := money.Cents(1), total
	if total < 0 {
		step, left = -1, -total
	}
	for i := n - 1; left > 0; i = (i - 1 + n) % n {
		parts[i] += step
		left--
	}
	slices.Sort(parts)
	if step < 0 {
		slices.Reverse(parts)
	}
	return parts
}
```

Comparing two implementations is called **differential testing**. It is very effective for code that has a fast path: a cache in front of a database, a hand-optimized parser, a new version of an algorithm that must give the same results as the old one. The reference can also be the old version of the code, kept in the test file during a rewrite.

### The fuzz test

```go title="internal/money/fuzz_test.go"
func FuzzSplit(f *testing.F) {
	f.Add(int64(100), uint8(3))
	f.Add(int64(-100), uint8(3))
	f.Add(int64(2), uint8(4))
	f.Fuzz(func(t *testing.T, total int64, n uint8) {
		if n == 0 || total > 1_000_000 || total < -1_000_000 {
			t.Skip() // splitSlow needs |total| steps
		}
		got := money.Split(money.Cents(total), int(n))
		// Differential: the fast and the slow version must agree.
		if want := splitSlow(money.Cents(total), int(n)); !slices.Equal(got, want) {
			t.Fatalf("Split(%d, %d) = %v, reference %v", total, n, got, want)
		}
		// Metamorphic: n more cents means one more cent in each part.
		more := money.Split(money.Cents(total)+money.Cents(n), int(n))
		for i := range got {
			if more[i] != got[i]+1 {
				t.Fatalf("Split(%d, %d) = %v, but Split(%d, %d) = %v", total, n, got, total+int64(n), n, more)
			}
		}
	})
}
```

```sh
go test ./internal/money -run '^$' -fuzz FuzzSplit -fuzztime 20s
```

```text
fuzz: elapsed: 0s, gathering baseline coverage: 3/3 completed, now fuzzing with 16 workers
fuzz: elapsed: 0s, execs: 54 (449/sec), new interesting: 9 (total: 12)
--- FAIL: FuzzSplit (0.12s)
    --- FAIL: FuzzSplit (0.00s)
        fuzz_test.go:46: Split(-16, 139) = [0 0 0 ... 0 -1 -1 ... -1], but Split(123, 139) = [0 0 ... 0 1 1 ... 1]

    Failing input written to testdata/fuzz/FuzzSplit/5eb36dce742e42cc
    To re-run:
    go test -run=FuzzSplit/5eb36dce742e42cc
FAIL
```

The fuzzer needed 54 inputs and 0.12 seconds. But look closely: this time the **code is right, and the property is wrong**. `Split(-16, 139)` puts the sixteen `-1` cents in the last parts. `Split(123, 139)` puts the 123 `+1` cents in the last parts too. Both follow the rule "the last parts get the extra cents". Comparing them position by position is wrong, because the parts that change are not the same ones when the total crosses zero. The relation holds for the **sorted** parts:

```go
// Metamorphic: n more cents means one more cent in each part.
// Compare sorted parts: which part gets the extra cent may change
// when the total crosses zero.
more := money.Split(money.Cents(total)+money.Cents(n), int(n))
plusOne := slices.Sorted(slices.Values(got))
for i := range plusOne {
	plusOne[i]++
}
if !slices.Equal(plusOne, slices.Sorted(slices.Values(more))) {
	t.Fatalf("Split(%d, %d) = %v, but Split(%d, %d) = %v", total, n, got, total+int64(n), n, more)
}
```

```text
fuzz: elapsed: 30s, execs: 4392219 (137092/sec), new interesting: 84 (total: 97)
PASS
ok  	example.com/shop/internal/money	30.115s
```

4.4 million inputs in 30 seconds, no failure. This is a normal experience with properties: sometimes the failure is in the property. That is still useful. A wrong property is a wrong belief about the code, and it is better to learn that from a fuzzer than from a customer.

The failing input stays in `testdata/fuzz/FuzzSplit/`. It is a small text file:

```text
go test fuzz v1
int64(-16)
byte('\u008b')
```

Commit it. Plain `go test`, without `-fuzz`, runs every file in that folder, plus the `f.Add` seeds, as normal test cases:

```text
=== RUN   FuzzSplit/seed#0
=== RUN   FuzzSplit/seed#1
=== RUN   FuzzSplit/seed#2
=== RUN   FuzzSplit/5eb36dce742e42cc
--- PASS: FuzzSplit (0.00s)
```

## Property tests in CI

- **Property tests run on every PR.** They are normal tests. 10,000 inputs of a small function take milliseconds.
- **Random seeds in CI are fine, if the seed is printed on failure.** Each run explores new inputs. A failure is never "flaky": the printed command replays it. If your team prefers fully repeatable CI, use a fixed seed in CI and random seeds on developer machines.
- **Fuzzing runs on a schedule**, for example nightly for 10 minutes per target, not in every PR. The engine needs time, and its results are not repeatable in a fixed time.
- **Keep the corpus.** Commit the inputs that failed. Cache the generated corpus (`$(go env GOCACHE)/fuzz`) between nightly runs, so each run starts where the last one stopped.
- **Fuzz what parses untrusted input** first: request bodies, file formats, IDs, amounts. These are the security bugs too.

## Try it

1. Copy the float version of `Split` and `TestSplitProperties`. Run the test several times. Do all seeds shrink to the same input?
2. Remove `shrink` from the failure message. How long does it take you to understand the bug from the big input alone?
3. Add the round-trip property to the SKU parser from [Testing](../go/testing.md#fuzzing-generated-inputs-find-edge-cases) and fuzz it for one minute.
4. Write a property for `refund.Amount` from the [previous page](specs-as-tests.md): "asking for less never gives more". Is it true?

## Traps

!!! warning "Trap 1: the property repeats the implementation"

    `want := total/n; if parts[0] != want ...` is the same calculation as the code. If the code is wrong, the
    property is wrong in the same way. A property must be simpler than the code, or come from a different angle.

!!! warning "Trap 2: inputs that never reach the interesting cases"

    `rng.Int64()` almost never gives 0, 1 or a negative number in the range that matters. Choose generators on
    purpose: small numbers, edges, empty inputs, and some large ones. Check what you generate with `t.Log` once.

!!! warning "Trap 3: unseeded random tests"

    A random test that fails once and can't be repeated is worse than no test: people learn to re-run CI until
    it is green. Always print the seed, and always accept it as an input.

!!! warning "Trap 4: skipping too much"

    `t.Skip()` for every input that is "not interesting" can skip almost everything. The fuzzer then reports
    millions of executions and tests nothing. Count the skips once, or shape the input instead of skipping it.

## Check yourself

??? question "1. Name a property of `Split` that does not need the exact answer."

    The parts add up to the total. There are exactly `n` parts. Any two parts differ by at most one cent.
    Adding `n` cents to the total adds one cent to each part.

??? question "2. Why is shrinking worth the extra code?"

    A random failing input (218,883 cents over 45 parts) hides the cause. The shrunk input (2 cents over 4 parts) shows
    it at once. Debugging time drops from minutes to seconds, and the shrunk input is a good regression example.

??? question "3. The fuzz test failed, and the code was correct. What went wrong, and was the run useful?"

    The metamorphic property was too strict: it compared parts by position, but the positions that change are
    different when the total crosses zero. The run was useful: it corrected a wrong belief about the code.

??? question "4. What is the difference between a property test with `math/rand/v2` and a fuzz test?"

    The property test chooses inputs at random. The fuzzer chooses them with coverage feedback: it keeps inputs that
    reach new branches and mutates them. The fuzzer is better at finding rare paths; the property test is fast,
    repeatable with a seed, and supports any input type you can generate.

??? question "5. When is a reference implementation a good oracle?"

    When it is much simpler than the real code, so that it is obviously correct, even if it is slow. Examples: the
    old version during a rewrite, a naive loop next to an optimized one, a database query next to a cache.

## Recap

- A property is true for every input. It finds the inputs that you didn't write down.
- Common patterns: invariants, round trips, a reference implementation, metamorphic relations, idempotence, never fails.
- With the standard library: a property function, a seeded `rand.NewPCG`, a printed seed, and a small shrinker.
- Fuzzing chooses inputs with coverage feedback. Commit the failing inputs in `testdata/fuzz/`.
- Differential testing compares fast code with a slow, obviously correct version.
- Sometimes the property is wrong. That is still a finding: fix the belief, then keep the test.
