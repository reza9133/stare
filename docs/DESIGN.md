# Design notes

## The problem

A written promise is only worth as much as the consistency with which it is applied. Whoever
holds the money reads the words, and can read them one way on Monday and another on Friday.
Putting a model behind the decision does not fix this by itself: two independent calls can treat
like cases differently. Stare makes earlier decisions part of the input of later ones, and makes
departures from them visible and checkable.

## Choices

**The model picks discrete facts only.** It chooses an article (a number) and a verdict (two
values). Percentages are published in advance by the issuer. Validators can therefore compare
decisions exactly, with no tolerance bands on money.

**Docketing and hearing are separate transactions.** Between the two model calls the contract,
not a model, selects the case law: by policy and article, newest appellate holdings first. The
selection cannot be steered by a prompt, anyone can preview it with `get_binding_precedents`,
and the issuer can answer it before the hearing.

**Naming an article is an argument, not a fact.** Whoever chooses the article chooses the
percentage, and a 0% article is worth the whole award. An earlier version let an appellant pick
it freely, so an issuer could appeal a valid grant under the GPL exclusion and win by
construction. Now the article that moves money is always one that validators picked themselves:
at docketing, or at confirmation. Confirmation is a separate call without case law or the first
ruling, so that it is a classification and not a review of someone's proposal.

**A dismissal keeps the other side's right.** The first fix allowed one appeal per case, full
stop. With a partial award both sides can appeal, so either could file a hopeless appeal first
and lock the other out for the price of the stake. A dismissed appeal now reopens the window
for the other side only, once.

**Holdings are reviewed because they are inputs.** A rationale that nobody reads back can be
left unverified. A holding is fed into every later hearing of its article, so a validator checks
the leader's text against the policy, the facts and the page before agreeing. Reasoning text is
never fed back.

**A consistency rule in code.** "Follow" with the opposite verdict, or "overrule" of an agreeing
precedent, is rejected as malformed no matter which node produced it. `follow` and
`distinguish` are then written from the two verdicts, so no leader can choose a label that
changes a counter or slips past the dead-law rule. Only `overrule` is a choice, and it is
compared exactly.

**Law changes only by overruling.** An earlier draft also refused to publish a first-instance
holding if a newer appellate holding with the opposite verdict had appeared. That was wrong:
opposite verdicts on different facts are not a conflict of law, and the contract cannot tell
them apart. Only an overruled precedent that a ruling agreed with blocks publication.

**The admission review.** The policy text goes into every prompt, so the issuer is an injection
source too. Validators review it once, before it can take money, and its articles cannot change
afterwards. They have to agree on the refusal's defect category as well as on the refusal.

**Retrieval by article instead of embeddings.** Deterministic, auditable, and needs no extra
runner dependency. The cost is that one article's case law is searched newest first (the last 40
entries), not by similarity.

## Untrusted text

- Invisible and bidirectional control characters are removed from all stored and quoted text.
  Zero-width joiners survive only between two non-ASCII characters, where scripts and emoji need
  them; they cannot split an ASCII word.
- Every quoted block sits between `BEGIN_UNTRUSTED_*#tag` and `END_UNTRUSTED_*#tag`. The tag
  hashes all quoted content including the fetched page, so no author can write their own tag.
  The delimiter words are also rewritten inside quoted text.
- Each side's attempts to steer the decision are a separate yes/no finding that validators must
  agree on, because it moves a bond.

These reduce prompt injection; they cannot prove a model will never be swayed.

## Money

All value enters through `deposit_credit` and leaves through `withdraw_credit`. At every moment

```
contract balance >= credits + reserves + filing bonds + appeal bonds
```

Filing commits `requested x largest article percentage + one bond`, the most a case can ever
take from the reserve (award plus a penalty on the issuer).

## Consensus behaviour

Every model block uses `gl.vm.run_nondet` with its own validator function. A malformed model
answer raises in the leader, so validators disagree and rotate. If they never agree, the
transaction changes nothing and can be sent again; deadlines make sure an unheard case still
ends, with bonds returned. A transaction may hold two blocks (confirmation, then hearing);
storage is written only after the last one.
