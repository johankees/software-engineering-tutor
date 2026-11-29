# Testing in production

## Why care?

A change passed every gate: specs, properties, mutation testing, static analysis, the full suite with `-race`. It is merged. Is it correct?

For most of what matters, yes. But some questions can only be answered by production itself:

- Does the new query plan stay fast with **real data**, 400 million rows and a skewed customer table?
- Does the new code behave with **real traffic**: old mobile clients, odd headers, a burst at 9:00?
- Does it work with the **real configuration**, real secrets, real network policies, real versions of the services it calls?
- Is the feature what the business **actually wanted**, when real users use it?

A classic answer was a staging environment, and a user acceptance test (UAT) by the business in that environment. Staging is useful, and it still lies. Its data is small and clean, its traffic is synthetic, and its configuration drifts from production. A UAT round takes days, so changes are batched into big releases, and big releases are the risky ones.

**Testing in production** does not mean "skip testing and see what happens". It means: release in a controlled way, measure, and let the measurements decide, automatically. Every technique on this page has the same three goals: **limit who is affected, detect problems fast, and recover without a human**.

## The idea: four tools

| Tool                   | Question it answers                                    | Without it                               |
| ---------------------- | ------------------------------------------------------ | ---------------------------------------- |
| **Feature flags**      | Who sees the new behavior?                             | Deploy means release: everybody, at once |
| **Canary analysis**    | Is the new version worse than the old one, right now?  | You find out from customer complaints    |
| **SLO-based rollback** | Is the service still good enough for users?            | A human looks at dashboards at 3 a.m.    |
| **Synthetic checks**   | Does the most important user journey work, end to end? | Silence when nobody is using it          |

Together they replace the gates that QA and UAT used to be, at the stage where the information is real:

```mermaid
flowchart LR
    MERGE[Merged, all gates green] --> DEPLOY[Deploy, flag off]
    DEPLOY --> SYN1{Synthetic checks}
    SYN1 -->|ok| CAN[Canary 5%]
    SYN1 -->|fail| RB[Roll back]
    CAN --> JUDGE{Canary vs baseline<br/>+ SLO}
    JUDGE -->|worse| RB
    JUDGE -->|ok| FULL[100%, flag off]
    FULL --> FLAG[Flag on: internal users,<br/>then 1%, 10%, 100%]
    FLAG --> SLO{SLO burn rate}
    SLO -->|burning| KILL[Flag off]
```

Note the two separate rollouts. The **deploy** puts new code on the servers, behind a flag that is off, and the canary checks that the new binary is healthy. The **release** turns the flag on for more and more users, and the SLO checks that the new behavior is healthy. Each one can be undone in seconds, without the other. [Feature flags](../delivery/feature-flags.md) and [Deployment strategies](../delivery/deployment-strategies.md) show the mechanics. This page is about the **decisions**: how a machine decides that a canary is bad, and how to test a live system safely.

### What happened to UAT

User acceptance still happens. It moves:

1. **Before the code:** the product owner approves the spec tests ([Specifications as tests](specs-as-tests.md)). That is acceptance of the rules.
2. **In production, behind a flag:** the flag is on for the product owner, the team and internal users first (this is often called **dogfooding**). They use the real feature, with real data, in the real system. That is acceptance of the experience.
3. **With real users, gradually:** 1%, 10%, 50%. The metrics accept or reject it: errors, latency, and business numbers like conversion or refund rate.

??? term "Conversion rate"

    The share of visitors who complete a goal, such as placing an order: 30 orders from 1,000 visits is a 3% conversion rate. A change can have no errors and normal latency and still lower it, for example with a confusing button. That is why business metrics belong in the release decision.

There is no separate environment to keep in sync, and no batch of changes waiting for a sign-off meeting.

## Under the hood: canary analysis

A **canary** is a small share of production traffic that goes to the new version, while the rest stays on the old one (the **baseline**). The question is simple to say: "is the canary worse?" It is surprisingly easy to answer badly.

- **Compare with the baseline, at the same time.** Not with yesterday. Traffic at 14:00 is different from traffic at 02:00. A shared dependency may be slow for both. Only the baseline sees the same conditions.
- **Wait for enough data.** With 300 requests and an error rate of 0.05%, the expected number of errors is 0.15. Zero errors and one error are both normal luck. A decision on that is a coin toss.
- **"Worse" must be more than noise.** If the baseline fails 45 of 90,000 requests and the canary 17 of 30,000, the canary's rate is a little higher. Is it really worse, or chance?

The last question is a classic statistics problem: comparing two proportions. The **two-proportion z-test** computes how many **standard errors** the canary's rate is above the baseline's. A standard error is the size of the normal random variation for this many requests. A `z` of 0.5 is everyday noise. A `z` above 3 happens by chance only about once in 700 comparisons. That is strong evidence that something is really different.

Here is a small judge, as a command that a pipeline can call:

```go
// Command canaryjudge compares the error rate of a canary with the baseline
// (the old version, at the same time, on the same kind of traffic) and decides.
//
//	usage: canaryjudge <baseline requests> <baseline errors> <canary requests> <canary errors>
//
// Exit status: 0 promote, 1 roll back, 3 wait for more data.
package main

const (
	minRequests = 1000  // below this, the canary rate is mostly noise
	maxRate     = 0.001 // the SLO: at most 0.1% of requests may fail
	zLimit      = 3.0   // "worse" must be about 3 standard errors away, not luck
)

func judge(baseReq, baseErr, canReq, canErr float64) (string, string) {
	if canReq < minRequests || baseReq < minRequests {
		return "wait", fmt.Sprintf("canary has %.0f requests, need %d", canReq, minRequests)
	}
	pb, pc := baseErr/baseReq, canErr/canReq
	// Two-proportion z-test: how many standard errors is the canary's rate above the baseline's?
	p := (baseErr + canErr) / (baseReq + canReq)
	se := math.Sqrt(p * (1 - p) * (1/baseReq + 1/canReq))
	z := 0.0
	if se > 0 {
		z = (pc - pb) / se
	}
	rates := fmt.Sprintf("baseline %.3f%%, canary %.3f%%, z = %.1f", 100*pb, 100*pc, z)
	switch {
	case pc > maxRate && z > zLimit:
		return "rollback", rates + ": canary is worse and breaks the SLO"
	case pc > maxRate:
		// The canary did not cause this. Blocking it could block the fix.
		return "promote", rates + ": not worse than baseline; the baseline itself breaks the SLO"
	default:
		return "promote", rates
	}
}
```

(`main` parses the four numbers and maps the decision to the exit status.) Four situations:

```text
$ canaryjudge 90000 45 300 0
wait: canary has 300 requests, need 1000
exit 3

$ canaryjudge 90000 45 30000 14
promote: baseline 0.050%, canary 0.047%, z = -0.2
exit 0

$ canaryjudge 90000 45 30000 150
rollback: baseline 0.050%, canary 0.500%, z = 16.8: canary is worse and breaks the SLO
exit 1

$ canaryjudge 90000 180 30000 66
promote: baseline 0.200%, canary 0.220%, z = 0.7: not worse than baseline; the baseline itself breaks the SLO
exit 0
```

1. **Too early.** 300 requests is not enough to say anything. Zero errors is not good news yet. Wait.
2. **Healthy.** The canary's rate is even slightly lower. `z = -0.2` is noise. Promote.
3. **Broken.** Ten times the baseline's error rate, and `z = 16.8`: this is not luck. Roll back, automatically.
4. **Both bad.** The service breaks its SLO, but the canary is no worse than the baseline (`z = 0.7`). The new version did not cause it, and might even be the fix. The SLO alert pages a human for the service. The canary judge doesn't block the release for a problem it didn't create.

Case 4 shows why the judge needs **two** conditions: worse than the baseline, **and** worse than the SLO allows. A canary that is "statistically worse" at 0.0001% versus 0.00005% is real but harmless: the SLO says what matters to users.

### In real pipelines

Tools do this for you, and do more: Argo Rollouts (with an `AnalysisTemplate`), Flagger, and Spinnaker's Kayenta query Prometheus or another metrics system at each step, and compare several metrics at once, such as error rate, p99 latency and saturation (see [Progressive delivery](../delivery/deployment-strategies.md#progressive-delivery-let-the-metrics-decide)). The ideas are the ones above. Know them, so that you can choose the thresholds, and so that you understand why a canary was rolled back.

Checking only the error rate is a common gap. A release can double the latency without a single error. Judge at least errors **and** latency, and for important flows, a business metric.

## SLO-based rollback

The canary judge decides in minutes, on a small share of traffic. The **SLO** watches the whole service, all the time. An SLO such as "99.9% of order requests succeed, over 30 days" gives an **error budget**: 0.1% of requests may fail. The **burn rate** says how fast the budget is being used. A burn rate of 14.4 for one hour means 2% of the monthly budget is gone in that hour ([SLOs and alerting](../observability/slos-and-alerting.md) shows the rules).

Connect the two. When a fast burn alert fires within, say, 30 minutes of a deploy or a flag change, the first action is automatic: undo the last change. Roll back the deploy, or turn the flag off. Then a human investigates. Rolling back first is safe, because the change was small and the old version was healthy minutes ago. Investigating first, while users get errors, is the expensive order.

## Synthetic checks: a robot customer

Canaries and SLOs measure **real traffic**. When there is little traffic (at night, for a new feature, for a rare flow like refunds), they see little. A **synthetic check** creates its own traffic: a program that runs a user journey against production, every minute and after every deploy step, and fails loudly when a step fails or is too slow.

Here is one for the shop: health, place an order, read it back. Each step has a **latency budget**:

```go
// The journey uses a test customer that exists in production, marked as a test
// account: reports and billing skip it, and its orders are never shipped.
const testCustomer = "cust-synthetic-01"

var journey = []step{
	{"health", 200 * time.Millisecond, func(ctx context.Context, c *client) error {
		_, err := c.do(ctx, "GET", "/healthz", nil, http.StatusOK)
		return err
	}},
	{"place order", 500 * time.Millisecond, func(ctx context.Context, c *client) error {
		body := fmt.Sprintf(`{"customer":%q,"sku":"BOOK-0042","quantity":1}`, testCustomer)
		data, err := c.do(ctx, "POST", "/v1/orders", []byte(body), http.StatusCreated)
		if err != nil {
			return err
		}
		var created struct{ ID string }
		if err := json.Unmarshal(data, &created); err != nil || created.ID == "" {
			return fmt.Errorf("no order id in %q", data)
		}
		c.orderID = created.ID
		return nil
	}},
	{"read order", 300 * time.Millisecond, func(ctx context.Context, c *client) error {
		data, err := c.do(ctx, "GET", "/v1/orders/"+c.orderID, nil, http.StatusOK)
		if err != nil {
			return err
		}
		var got struct{ Customer, SKU string }
		if err := json.Unmarshal(data, &got); err != nil {
			return err
		}
		if got.Customer != testCustomer || got.SKU != "BOOK-0042" {
			return fmt.Errorf("read back %+v, want the order just placed", got)
		}
		return nil
	}},
}
```

Every request is **marked**, so that the rest of the system can recognize it:

```go
// Mark the traffic: logs, metrics and SLOs can tell it from real users.
req.Header.Set("User-Agent", "synthetic-check/1")
req.Header.Set("Synthetic", "true")
```

And the budget is a **deadline**, not a measurement after the fact. A slow step fails at its budget; it doesn't hang the check:

```go
for _, s := range journey {
	// The budget is a deadline: a slow step fails, it does not hang the check.
	ctx, cancel := context.WithTimeout(context.Background(), s.budget)
	start := time.Now()
	err := s.run(ctx, c)
	cancel()
	took := time.Since(start).Round(time.Millisecond)
	if err != nil {
		fmt.Printf("FAIL  %-12s %6s  %v\n", s.name, took, err)
		failed = true
		break // later steps depend on this one
	}
	fmt.Printf("ok    %-12s %6s  (budget %s)\n", s.name, took, s.budget)
}
```

Against a small stand-in for the orders service, first healthy, then with slow reads, as after a deploy that dropped an index:

```sh
synthetic http://127.0.0.1:8099; echo "exit $?"
```

```text
ok    health          2ms  (budget 200ms)
ok    place order     1ms  (budget 500ms)
ok    read order      1ms  (budget 300ms)
exit 0
```

```text
ok    health          1ms  (budget 200ms)
ok    place order     1ms  (budget 500ms)
FAIL  read order    301ms  Get "http://127.0.0.1:8099/v1/orders/ord-1": context deadline exceeded
exit 1
```

The health check passed in both runs. A service can be "up" and still be broken for its users. Health endpoints answer "is the process alive?". Synthetic checks answer "can a customer do their job?".

Use the same program in three places:

1. **In the deploy pipeline**, after each step (new Pods ready, canary at 5%, 100%). A failure stops the rollout.
2. **On a schedule**, every minute, from outside your network, so it sees what customers see: DNS, TLS, load balancer, CDN.
3. **As an SLI.** The success rate of synthetic checks is a good SLO for low-traffic flows.

## Testing live systems safely

Production holds real customers, real money and real data. Tests there need rules of their own:

- **Test accounts are real accounts, marked as test.** `cust-synthetic-01` exists in the production database, with a flag that billing, shipping, emails, analytics and reports respect. Never invent IDs that might belong to someone.
- **No real money, no real side effects.** Payment providers have test modes and test cards. Use them for synthetic orders, and make sure the code path is chosen by the account, not by a header that anyone could send.
- **Mark and exclude.** Synthetic traffic has its own user agent and header. Exclude it from business metrics, but **include** it in error and latency SLIs, or you lose the signal you wanted.
- **Clean up, idempotently.** A check that creates an order should cancel it, or the test account collects thousands of open orders. Cleanup must work even if the last run crashed halfway.
- **Least privilege.** The synthetic check's credentials can only act on the test accounts. If they leak, the damage is small. Store them like any other secret ([Secrets management](../security/secrets-management.md)).
- **Read-only first.** Shadow traffic (copying real requests to the new version and throwing away its answers) and dark launches (running the new code path but not showing its result) test with real inputs and no user-visible effect. They need care with anything that writes: a shadow request must never send an email or charge a card.

??? term "Least privilege"

    Give each person, program or credential only the access it needs for its job, and nothing more. A synthetic check that can only touch test accounts can't harm real customers, even if its key is stolen or its code has a bug. [Security](../security/index.md) applies the same rule everywhere.

## Traps

!!! warning "Trap 1: deciding on too little data"

    A canary with 200 requests and zero errors "looks fine". It proves nothing at a 0.05% error rate. Set a minimum
    sample size, and wait for it.

!!! warning "Trap 2: comparing with yesterday"

    Traffic, dependencies and load change by the hour. A canary must be compared with a baseline that runs at the same
    time, on the same kind of traffic.

!!! warning "Trap 3: only the error rate"

    A release can double latency, or halve the conversion rate, without one error. Judge errors, latency, and for key
    flows a business metric.

!!! warning "Trap 4: synthetic checks that test the health endpoint"

    `/healthz` returns 200 while the order flow is broken. A synthetic check must walk a real journey and check the
    result, not only the status code.

!!! warning "Trap 5: test data that leaks into real processes"

    A synthetic order that is shipped, invoiced or counted in revenue is a production incident caused by a test.
    Mark test accounts at the data level, and test that every downstream system respects the mark.

## Check yourself

??? question "1. Staging passed. Name three things that only production can show."

    Behavior with real data volume and distribution (query plans), real traffic mix (old clients, bursts), and real
    configuration and dependencies (secrets, network policies, versions of other services). Also: whether users
    actually want the feature.

??? question "2. Why does the canary judge compare with a baseline at the same time, instead of with last week's error rate?"

    Conditions change: time of day, traffic mix, slow dependencies. The baseline experiences the same conditions as
    the canary, so the only difference left is the new version.

??? question "3. The canary has a higher error rate than the baseline, with z = 0.7. What does that mean?"

    The difference is within normal random variation for this many requests. It is not evidence that the canary is
    worse. With z above about 3, it would be.

??? question "4. The baseline and the canary both break the SLO. Should the judge roll back the canary?"

    No. The canary is not worse, so it didn't cause the problem, and rolling it back may block a fix. The SLO alert
    should page a human for the service as a whole.

??? question "5. Why can a synthetic check catch problems that the SLO on real traffic misses?"

    At night, or for rare flows, there is little real traffic, so the SLO sees few requests and reacts slowly. The
    synthetic check creates its own traffic, all the time, and walks the full journey.

??? question "6. Where did UAT go in this model?"

    The product owner accepts the rules as spec tests before the code exists, then accepts the experience in
    production behind a flag that is on only for internal users. Real users get it gradually, and metrics decide.

## Recap

- Testing in production means controlled release with automatic decisions, not "ship and hope".
- Separate deploy (canary checks the binary) from release (a flag, checked by the SLO). Each can be undone in seconds.
- Canary analysis: compare with a baseline at the same time, wait for enough data, require "worse than noise" (z above about 3) **and** worse than the SLO.
- On a fast SLO burn right after a change, undo the change first, then investigate.
- Synthetic checks walk real journeys with latency budgets, after every deploy step and every minute.
- Test accounts are real and marked; no real money; mark synthetic traffic; clean up; least privilege.
- UAT moves to the spec (before the code) and to a flag for internal users (in production).
