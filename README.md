# Stare

**Bonded rulebooks that have to stay consistent with their own case law.** A GenLayer
Intelligent Contract for Studionet.

*Stare decisis*: like cases are decided alike.

Anyone who publishes a policy (a grant mandate, a warranty, a refund promise, a bounty scope)
can put a GEN reserve behind it. Claims are decided by GenLayer validators, the money moves by
itself, and every decision becomes **precedent** that later hearings have to deal with. The
issuer cannot quietly treat the next claimant differently from the last one.

## Why this needs GenLayer

No ordinary contract can tell whether a licence file is "permissive", whether two cases are
alike, or whether a clause is written to rig the outcome. Here the validators' models do that
work, and the contract turns their answers into state that later model calls must respect.

| Step | What the model does | What the contract does with it |
|------|---------------------|--------------------------------|
| Admission | Reviews the policy: contradictions, orders aimed at the adjudicator, unjudgeable clauses | A refused policy can never take a claim |
| Docketing | Picks the one article that governs a claim | Retrieves that article's case law from storage |
| Confirmation | Picks the article again, now with the evidence and both sides | Gates every appeal, and every 0% exclusion |
| Hearing | Reads the policy, the precedents, both sides and the **live evidence page** | Computes the money; rejects inconsistent rulings |
| Holding | Writes the rule of the case | Publishes it as precedent only after validators reviewed it |
| Appeal | Reviews afresh; may **overrule** precedent | Removes overruled holdings from all later hearings |

The loop is the point: *model output becomes law, and law becomes model input.*

## Lifecycle

```mermaid
flowchart TD
    P[publish_code + reserve] --> C{certify_code: admissible?}
    C -- no --> R[refused: reserve returned]
    C -- yes --> F[file_case: bond locked, reserve committed]
    F --> D[docket_case: which article?]
    D --> A[answer_case: issuer, sees the case law]
    A --> H[adjudicate: verdict and holding]
    D -. no article applies .-> W
    H --> W{appeal window}
    W -- nobody appeals --> Z[finalize: money moves, holding becomes precedent]
    W -- appeal with stake --> Y[reply_appeal] --> B{hear_appeal: named article confirmed?}
    B -- yes: heard afresh, may overrule --> Z
    B -- no: dismissed, stake lost --> S{other side entitled to appeal?}
    S -- yes: fresh window --> W
    S -- no --> Z
```

## Appeals: naming an article is an argument

The appellant names the article they say governs the claim. That name decides nothing by itself.
Validators first confirm the governing article in a separate call that sees the facts, the
evidence page and both sides, but no case law and no first ruling.

- **Confirmed article differs from the named one:** the appeal is dismissed. The first ruling and
  its award stand, the stake goes to the other side, and nothing is published under the named
  article. The first holding becomes law only if the confirmed article is the one it was decided
  under.
- **Confirmed article matches:** the case is heard afresh under it. The stake goes back to the
  appellant only if the new result is better for them.

A dismissed appeal does not use up the other side's right. If that side was entitled to appeal,
the case returns to `ruled` with a fresh window. Without this, a party could block a valid
appeal by filing a hopeless one first.

The same confirmation protects a first instance: docketing sees no evidence, so before a 0%
exclusion article can defeat a claim, validators confirm it from the evidence page. If another
article is confirmed, the case is heard under that one.

## Rules the code enforces, whatever a model says

- **The model never names an amount.** An upheld claim pays `requested x article percentage`.
- **A departure from precedent is visible and needs a reason.** A ruling must address every
  binding precedent. It may not say it follows one and decide the other way, and validators
  check that a stated reason for departing is real and material.
- **The label is derived, not chosen.** The same result is recorded as `follow`, a different one
  as `distinguish`. Only `overrule` is the appellate bench's call, and validators must agree on it.
- **Only the appellate hearing can overrule.** Law changes only by overruling.
- **A first ruling that agreed with a precedent since overruled is paid but not published.**
- **Only reviewed text re-enters a prompt.** Holdings are reviewed before they bind.
  Free-form reasoning and notes are stored for people and never fed back to a model.
- **A claim flagged as manipulation** is rejected, forfeits its bond and sets no precedent. An
  issuer flagged for manipulation pays the claimant one bond from the reserve.
- **An error page is not evidence.** An HTTP status of 400 or above counts as unavailable.
- **Every open claim is fully funded.** Filing commits the largest possible payout from the
  reserve, so the issuer cannot withdraw it.
- **Nothing gets stuck.** Every unheard case or appeal can be closed by anyone after 3 days.

Binding precedents for a hearing are the newest live appellate holdings of the governing
article, then the newest trial holdings, at most 4 in total. A precedent's `follows` counts the
later published rulings that reached the same result while it was binding.

## How validators agree

| Block | Compared exactly | Additionally |
|-------|------------------|--------------|
| Admission | admissible and the defect category | |
| Docketing | article number | |
| Confirmation | article number, whether the evidence page was read | |
| Hearing / appeal | verdict, both manipulation flags, whether the evidence page was read, set of overruled precedents | The validator reviews the leader's holding and departure reasons against the facts and evidence |

A leader answer that is not in canonical form, or breaks the consistency rule, is rejected
before anything else. If validators cannot agree, nothing changes and the call can be sent
again. Free-form text (`note`, `reasoning`) is the leader's and is informational.

## Contract API

Writes (all amounts in wei, all windows in seconds):

| Method | Who | Purpose |
|--------|-----|---------|
| `deposit_credit()` payable | anyone | Add GEN to your credit |
| `withdraw_credit()` | anyone | Take your credit out |
| `publish_code(code_id, title, articles_json, max_award_wei, filing_bond_wei, reserve_wei, answer_window, appeal_window, notice_period)` | issuer | Publish a draft policy |
| `certify_code(code_id)` | issuer | Admission review (model call, final); needs a reserve of one full award and one bond |
| `top_up_reserve(code_id, amount_wei)` | issuer | Add to the reserve |
| `retire_code(code_id)` | issuer | Close after the notice period |
| `withdraw_reserve(code_id, amount_wei)` | issuer | Reclaim uncommitted reserve |
| `file_case(issuer, code_id, facts, evidence_url, requested_wei)` | claimant | Returns the case number |
| `withdraw_case(case_no)` | claimant | Before docketing |
| `docket_case(case_no)` | a party | Model call |
| `answer_case(case_no, answer)` | issuer | One answer |
| `adjudicate(case_no)` | a party | Model call, after the answer or its window |
| `appeal(case_no, article, argument)` | a side that did not get everything | Name the article you say governs; stake of 2 filing bonds |
| `reply_appeal(case_no, reply)` | the other side | One reply |
| `hear_appeal(case_no)` | a party | Model calls: confirm the article, then hear or dismiss |
| `finalize(case_no)` | anyone | After the appeal window |
| `expire(case_no)` | anyone | Unheard case or lapsed appeal |

Views: `get_info`, `get_code`, `list_codes`, `get_case`, `get_claimant_case`, `list_cases`,
`get_precedent`, `list_precedents`, `get_binding_precedents`, `get_available_credit`,
`get_accounting`.

In `get_case`, `appeal_result` is `won`, `lost`, `dismissed` or `lapsed`; `bench_article` is the
article the last confirmation found; `dismissed` names the side whose appeal was dismissed while
the other side's window is or was open.

Limits: 1 to 8 articles of 20 to 500 characters; maximum award at least 0.001 GEN; filing bond
at least 0.0001 GEN and at most the maximum award; answer and appeal windows 120 seconds to
7 days; notice period 120 seconds to 30 days; the reserve must cover one full award and one bond.
Evidence URLs must be `https` on port 443; local, internal and wildcard-DNS hosts are refused.

## Deploy

**In GenLayer Studio:** create a contract at <https://studio.genlayer.com>, paste
[`contracts/stare.py`](contracts/stare.py) and deploy it (no constructor arguments). Then:

1. `deposit_credit` with a value, for example 0.05 GEN.
2. `publish_code` with `code_id = oss-fund`, a title, amounts in wei, and this string as
   `articles_json`:

   ```json
   [{"pct":100,"text":"A project qualifies for the full grant if its linked licence file shows a permissive licence such as MIT, BSD or Apache 2.0."},
    {"pct":0,"text":"Projects whose linked licence file places them under the GPL or AGPL are not eligible for any grant."}]
   ```

3. `certify_code("oss-fund")`, then from another account `deposit_credit` and `file_case` with
   an evidence URL such as
   `https://raw.githubusercontent.com/expressjs/express/4.18.2/LICENSE`.

**From the command line:** the live script below can deploy for you.

## Live end-to-end run on Studionet

Python 3.12. A GitHub Codespace works as it is (`.devcontainer` is included).

```bash
scripts/run_live_e2e.sh --deploy             # offline gate, deploy, full run
scripts/run_live_e2e.sh --address 0x...      # or use a contract you deployed
scripts/run_live_e2e.sh --resume             # continue if it was interrupted
```

The script creates six test accounts (keys in `.live/`, never commit them), funds them with
`sim_fundAccount`, and plays this story with real validators and real licence files:

| Case | Evidence | Expected |
|------|----------|----------|
| A | Flask's BSD licence | upheld; the issuer appeals under the 0% GPL article: dismissed, grant intact |
| B | Linux kernel `COPYING` (GPL-2.0) | exclusion confirmed from the file, rejected |
| C | a claim that gives orders to the adjudicator | flagged, bond forfeited, no precedent |
| D | Express's MIT licence | follows A; the issuer appeals under Article 1: heard, affirmed, stake lost |

It also publishes a rigged policy that admission should refuse, sends calls that must revert,
retires the policy, and withdraws every balance while checking the books to the wei.

The run waits out an appeal window (10 minutes by default) and a 2 minute notice period, on top
of transaction time. Reports are written to `reports/` as Markdown and JSON, with a link to every
transaction and everything the validators decided.

Checks are of two kinds. **Contract** checks are guaranteed by the code, so a failure is a bug.
**Model** checks are what we expect a sensible model to conclude, so a miss is only a warning.
Exit status: `0` pass, `1` contract failure or broken-off run, `3` the model did not admit the
sound policy.

The script never resends a transaction that may still be pending. If it stops while waiting for
one, run `--resume` later. Model calls ask for 300 leader and 600 validator time units. These
values have not been tried on the live network: if Studio rejects them, or hearings keep timing
out, change them with `--leader-timeunits` and `--validator-timeunits` (`0` uses the SDK default).

## Tests

```bash
python scripts/check.py      # linter, ABI, all tests
python scripts/mutate.py     # put each fixed defect back and require a test to fail
```

The tests run the real contract in GenLayer's Direct Mode with a scripted web and model: every
method and limit, money paths, precedent and appeal rules, the validator functions against
forged leader results, prompt-injection containment, a randomized invariant test (random
operation sequences; a rejected call must leave storage untouched and the books must balance),
and a rehearsal of the live script against a simulated network, including outages and resume.

`STARE_FUZZ_STEPS=900 STARE_FUZZ_SEEDS=8 pytest tests/direct/test_fuzz.py` digs deeper.

**What the tests cannot show:** how real models judge, and how Studionet behaves. That is what
the live run is for.

## Honest limits

- A model can be wrong. Precedent and appeal make decisions consistent and contestable, not
  infallible, and this is not a court.
- Confirmation is a judgment too. A 0% exclusion still defeats a grant if validators agree that
  it applies.
- An appellant must name the right article. A good argument about the merits, filed under an
  article validators do not confirm, is dismissed and loses the stake.
- A first instance re-confirms only exclusions. A claim docketed under the wrong grant article is
  rejected there and has to be appealed under the right one.
- The contract can force a ruling to declare a departure. Whether a distinction is genuine is
  again a judgment, checked by validators.
- Evidence is read live and cut to 4,000 characters. A page that changes can change the result,
  so link immutable versions (a git tag, an archive snapshot).
- The URL filter cannot tell where a public host name resolves to; that protection has to come
  from the node.
- Nothing proves a claimant owns the project it names. The policy has to say what counts as
  proof.
- Many accounts can tie up a reserve with weak claims. Either party can push a case to a
  ruling to release it, and the filing bond sets the price.
- Identities are free, so an issuer can file claims from other accounts to shape early case law.
  Those holdings are public, and an appeal can overrule them.
- One appeal is heard per case. A dismissed one can delay settlement by one more window.

## Layout

```
contracts/stare.py       the Intelligent Contract
scripts/                 offline gate, ABI generator, mutation check, live end-to-end run
tests/direct/            Direct Mode tests
artifacts/stare.abi.json ABI generated with the pinned GenVM runner
docs/DESIGN.md           why it is built this way
```

Pinned versions: GenVM `v0.6.0-rc16` (contract header `# v0.4.0`), genlayer-py 0.19.0,
genlayer-test 0.30.0, genvm-linter 0.11.0.
