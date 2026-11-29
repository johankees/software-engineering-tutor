# Testing and validation

How a team proves that code is correct when much of it is written by AI, and when there is no separate test phase before a release.

## Why go deeper?

A coding agent can write a working-looking change in minutes. Reading and checking that change still takes a human much longer. So the slow step in software delivery has moved. It used to be writing code. Now it is **knowing that the code is right**.

The old answer to that question was a test phase: a QA team, a test environment, a user acceptance test (UAT) round, and a release a few weeks later. That model does not fit a team that merges many small changes a day ([trunk-based development](../delivery/trunk-based-development.md)). It also fits AI-written code badly:

- An agent writes tests for the code it just wrote. They pass, because they test what the code does, not what it should do.
- Coverage is 100%, and a changed `<` to `<=` still goes unnoticed.
- The examples in the tests are the easy ones. The bug is in the input nobody wrote down.
- Static checks run, and the warnings are ignored, because there are 400 of them.
- Everything passes in the test environment. Production has other data, other traffic and other failures.

??? term "QA (quality assurance)"

    The work of checking that software does what it should before users get it. In many companies it was a separate team of testers who received a finished release, tested it by hand or with scripts, and sent bugs back. UAT is the last round of that, done by the business people who asked for the feature.

This chapter shows a different model. Validation is not a phase at the end. It is a set of **automated checks at every step**, from the specification to production, and each check answers a clear question.

## The big picture

```mermaid
flowchart LR
    SPEC[Spec as tests<br/>written first] --> CODE[Code<br/>human or agent]
    CODE --> PROP[Properties<br/>and fuzzing]
    CODE --> STATIC[Static analysis<br/>and security]
    PROP --> MUT[Mutation testing:<br/>are the tests strong?]
    STATIC --> GATE{Quality gates<br/>in CI}
    MUT --> GATE
    GATE -->|merge| PROD[Production:<br/>flags, canary, SLOs,<br/>synthetic checks]
    PROD -->|bad signal| RB[Automatic rollback]
```

1. **The specification is executable.** People decide what correct means, and write it as tests _before_ the code. The agent's job is to make those tests pass without changing them.
2. **Tests check rules, not only examples.** Properties and fuzzing try thousands of inputs that nobody would write by hand.
3. **The tests themselves are tested.** Mutation testing changes the code on purpose and checks that some test fails.
4. **Machines read every line.** Static analysis finds whole classes of bugs, and security problems, without running the code.
5. **Gates decide, not people's mood.** A merge happens only when every required check is green. A check that can be ignored is not a gate.
6. **Production is the last test, and it is a controlled one.** Feature flags, canaries, SLOs and synthetic checks catch what no test environment can show, and roll back without a human.

## Where QA and UAT went

Removing a test phase does not remove the work that QA and UAT did. It moves that work:

| Old activity                   | Where it lives now                                                                                            |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------- |
| Test plan written by QA        | Acceptance criteria as tests, in the same PR as the code ([page 1](specs-as-tests.md))                        |
| Manual regression run          | The full automated suite on every PR ([page 5](quality-gates.md))                                             |
| Exploratory testing            | Properties and fuzzing ([page 2](properties-and-fuzzing.md))                                                  |
| "Did QA test enough?"          | Mutation score ([page 3](mutation-testing.md))                                                                |
| Security review before go-live | Static analysis and dependency checks in CI ([page 4](static-analysis.md))                                    |
| UAT sign-off by the business   | The product owner approves the spec tests; a flag releases to real users ([page 6](testing-in-production.md)) |
| Go/no-go meeting               | Canary analysis against the SLO, with automatic rollback                                                      |

People still matter. They decide **what** correct means, they review the specification, and they look at what the checks report. They stop doing the parts that a machine does faster and more reliably.

## Reading order

Each page builds on the one before it. The examples ran on 2026-11-28 on Linux (Ubuntu 24.04, kernel 5.15) with Go 1.27.4, gosec 2.30.0 and capslock 0.3.4. All Go code uses only the standard library.

| #   | Page                                                | You will learn                                                                        |
| --- | --------------------------------------------------- | ------------------------------------------------------------------------------------- |
| 1   | [Specifications as tests](specs-as-tests.md)        | Acceptance criteria as executable tests, written first; rule IDs; protecting the spec |
| 2   | [Properties and fuzzing](properties-and-fuzzing.md) | Invariants, seeded random inputs, shrinking, differential and metamorphic tests       |
| 3   | [Mutation testing](mutation-testing.md)             | Testing the tests: a small mutation tool in Go, mutation score versus coverage        |
| 4   | [Static analysis](static-analysis.md)               | `go vet`, `gosec`, capability analysis, and your own checker with `go/types`          |
| 5   | [Quality gates](quality-gates.md)                   | What a good gate is, the gates of this repository, diff coverage, flaky tests         |
| 6   | [Testing in production](testing-in-production.md)   | Deploy without QA or UAT: flags, canary analysis, SLO rollback, synthetic checks      |

## How each page works

The same shape as the rest of the site: **Why care?**, **The idea**, **Under the hood**, **Try it**, **Traps** and **Check yourself**. The running example is a small online shop, like the `orders` service in the [Go](../go/index.md) chapter. The basics of `go test`, table tests, fuzzing and the race detector are in [Testing](../go/testing.md). This chapter builds on them. How to review AI-written code is in [Reviewing AI-written code](../ai-engineering/reviewing-ai-code.md).
