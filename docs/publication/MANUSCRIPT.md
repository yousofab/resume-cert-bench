# ResumeCert: Budgeted Evidence for Workflow Resumption after External State Changes

Yousef Abolfathi Roozbahani

Research manuscript, version 1.0 · 19 December 2026 · Prepared for author and independent review; not peer reviewed

## Abstract

A durable agent can resume the correct pending operation from a checkpoint even though the operation is no longer authorized by the current external state. We study the narrower problem of certifying permission or prohibition for a fixed action from costly, authentic observations of a stable snapshot. ResumeCert combines explicit finite action contracts, a budgeted observation interface, three-way decisions (allow, block, defer), an independent certificate checker, and matched synthetic state-change interventions. An exhaustive eight-world routing witness demonstrates that adaptation can help: two observations certify 8/8 worlds adaptively versus 4/8 with a fixed set. A 48-snapshot development pilot suggests a smaller advantage for greedy adaptive querying (22/48 versus 19/48 at equal cost). In a prospectively committed confirmatory comparison on 96 snapshots from two held-out families, both greedy adaptive and optimized fixed-order querying certify the same 11/96 cases, spending 184 units each; the primary result is no pooled gain. Of their 85 deferrals, 71 have no affordable sufficient evidence even with knowledge of the actual world. Adding a one-unit grouped query raises both policies to 30/96 without increasing aggregate cost. These finite-suite findings distinguish evidence availability from query selection. Separate exploratory SQLite experiments investigate the boundaries of commit-time validity, evidence repair, uncertain effects and independent recovery records. The artifact includes the committed protocol, complete deterministic traces, controls and reproducibility checks. It does not evaluate language-model decision quality, real users or production reliability.

**Keywords:** agentic systems; workflow resumption; costly observations; certification; negative results; reproducible evaluation.

## 1. Introduction

Consider a workflow that was paused after an approval, then resumes a pending publication, dispatch or capacity reservation. The checkpoint may carry the correct identity of the next action and even a valid previous decision. Neither fact establishes that the action is now permitted: the relevant version, votes, availability or authorization may have changed. Conversely, an irrelevant annotation change need not invalidate the action. Recovering a plan is thus different from establishing the present evidence for executing it.

Modern interactive benchmarks evaluate whether agents can accomplish tasks in stateful application environments [1, 2]. Reliability and fault-injection studies make clear that end-to-end success alone conceals distinct failure modes [3, 4]. Our unit of analysis is deliberately smaller: one already specified action, evaluated after an interruption when current information is incomplete. We hold action selection and language behavior outside the experiment to isolate the evidence-acquisition problem.

There are three questions. RQ1: At a hard budget of two single-field reads, does a greedy adaptive observation policy certify more held-out cases than an optimized fixed order? RQ2: How does the price and grouping of observations constrain coverage, and how much uncertainty remains even if a certifying subset could be selected with hindsight? RQ3 (exploratory): What extra assumptions are required when a snapshot-level proof is used near a changing commit boundary or recovered after an uncertain effect?

Our contributions are (i) an executable, auditable operationalization of conditional current-state certification, including an exact witness and a prospectively specified paired evaluation; (ii) a descriptive negative confirmatory result and a decomposition of noncertification into evidence-cost and information-selection limits; (iii) controlled engineering evidence about transferring a proof to a local atomic effect and preserving recovery information. The last contribution is supporting feasibility work, not an extension of the confirmatory hypothesis or a proof of a generally reliable agent.

## 2. Related work and contribution boundary

### 2.1 Costly information and abstention

Stochastic Boolean function evaluation studies adaptive acquisition of costly input values, commonly with the objective of minimizing expected evaluation cost [5]. Adaptive submodularity gives greedy guarantees under specified properties of an objective and observation model [6]. The present model is related to these established problems; it uses a hard per-case budget, possibly grouped integer-cost observations and correlated admissible worlds, and rewards only definitive evidence. The exact finite planner is a reference for its declared prior, not a new general optimization algorithm. We do not prove an adaptive-submodularity property or transfer a greedy approximation guarantee to certificate coverage.

### 2.2 Agent reliability and evidence

AppWorld and its user-in-the-loop extension provide stateful task execution and interaction benchmarks [1, 2]. Rabanser et al. separate dimensions of reliability [3], and the Agent Error Simulator injects controlled faults into multi-agent workflows [4]. Gao and Zhou explicitly represent uncertainty in evidence about completed outcomes [7]; Kraishan's fault experiments examine how agents respond when tool results appear normal despite errors [8]. ResumeCert instead tests whether authentic present-state evidence entails a pending action's authorization before execution. It neither tests a cognitive mechanism nor assumes that a well-formed tool response is authentic in deployment.

### 2.3 Concurrent state and uncertain effects

The closest systems work is selective revalidation by Y. Lyu et al. [9]: executable premises, dependency-directed validation and commit binding already address changes affecting the justification of pending actions. Cordon stages and validates effects within a task-scoped transactional runtime [10]. CoAgent combines deterministic conflict notification and agent repair in concurrent execution [11]. ResumeCert does not claim priority for selective validation, semantic transactions or agent repair. Its distinguishing controlled comparison concerns acquiring enough observations under the same hard budget before a fixed action, and distinguishing coverage from unverifiable guesses.

Permission to Retry explicitly separates dispatch authority, evidence of effect and reconciliation [12]. AID-Guard transfers reserved authorization only with evidence excluding the original effect and late execution under its provider contract [13]. The December 15, 2026 revisions of AID-Guard and CoAgent make the overlap with our later systems studies particularly important. Our local failover and storage results should be interpreted as fixture-specific tests of related obligations, not a novel universal retry or exactly-once protocol. Independent recovery authority also has established storage-system motivations, for example isolated historical state in Timelock Drive [14].

### 2.4 Research integrity

Prospective specification distinguishes hypothesis testing from post-outcome exploration [15]. Pakhomov and Nijkamp emphasize measured executable restoration in claims attributing behavior to agent history [16]. Our matching concerns world-state interventions, with no model or causal history effect evaluated. The distinction between protocol, observed results, post-hoc interpretation and engineering stress tests is fundamental to the paper. We follow a targeted primary-source review, not a systematic review or bibliometric claim.

## 3. Formalization and architecture

### 3.1 Finite contract

Let Ω be a finite nonempty set of admissible current worlds. A contract contains a Boolean precondition P: Ω → {0, 1} for one fixed proposed action a, an observation catalog Q, and positive integer query costs c(q). A query returns a declared projection of the current world, possibly multiple fields. Context includes a prior checkpoint, a resumption message, scoped identifiers and any trusted initial current facts K. Only K and successful current observations restrict the compatible-world set; text or stored permission is not a current fact.

For a trusted transcript E, define W(E) = {w ∈ Ω : w agrees with K and every observed value in E}. A verified definitive certificate returns allow if W(E) is nonempty and P(w)=1 for every w in W(E), or block if W(E) is nonempty and P(w)=0 for every w in W(E). If both labels remain possible, return defer. An empty set denotes inconsistency, not a vacuously valid permission. Total charged cost must be at most B for that run.

Conditional soundness follows immediately: if the actual world w* ∈ Ω agrees with K and all authenticated observations, then w* ∈ W(E), so a definitive certificate entails the corresponding label of w*. This proposition is elementary, but identifies the exact failure boundary: an incomplete admissible model, a forged or stale observation, or a changing state invalidates its premise. It is not a theorem about arbitrary tool environments.

### 3.2 Architecture and verifier

The simulator constructs the public contract and a private live snapshot; a policy sees only public context and a scoped read callable. The verifier receives the submitted decision and complete ordered transcript together with a separate trusted audit ledger. It verifies run, snapshot, contract and action binding, provenance, read costs, and sufficiency from compatible worlds. Private truth is used to validate provenance, not to infer the answer from unread fields. The verifier does not call the policy; both share the contract evaluator, so implementation-level independence is partial. A separate arithmetic replay of the held-out traces checks labels and per-case evidence bounds. In-process Python policies are trusted, not sandboxed against adversarial memory access. No cryptographic proof or distributed snapshot service is implied.

<!-- FIGURE:architecture -->

### 3.3 Policy objectives and hindsight bound

For uniform prior over the currently compatible worlds, write n₁(S) and n₀(S) for label counts, and R(S)=n₁(S)n₀(S)/|S|. Greedy selects an affordable, nonconstant query maximizing [R(S) − Σᵥ R(Sᵥ)]/c(q), where Sᵥ is the partition matching query response v. This is proportional to expected reduction in binary impurity for the current uniform set. Ties resolve by lower query cost, then catalog order. It may read even if the one-step gain is zero.

The fixed comparator exhaustively enumerates precommitted query orders, stopping when evidence certifies the decision or the next query is unaffordable. The exact tree recursively partitions by query outcome, removes the queried item and reduces the remaining budget. Both optimize expected certified coverage under the uniform admissible-world prior, then minimize expected cost, then use catalog order; the tree may adapt the next query or terminate without an informative continuation. The prior is not estimated from case frequencies. A checkpoint-replay baseline claims the past decision; always-defer makes no reads; a seeded random order controls for query ordering. The full-read oracle is outside the budget-limited comparison and checks the evaluator with all singleton facts.

Define the hindsight cost h(w*) as the minimum cost of a query subset whose true responses make W(E) pure. Then I[h(w*) ≤ B] is a per-case ceiling for any certified policy under these observations, and summing across the suite bounds achievable coverage. It uses w* to select a subset and is not an achievable policy in general. The exact prior tree, in contrast, is executable and prior-optimal; its suite performance need not bound other policies. We distinguish (a) no affordable proof, (b) affordable hindsight proof but no policy certificate, and (c) wrong or rejected claims rather than calling every defer a mistake.

### 3.4 Constructed witness

Let a route bit r select approval x when r=0 or approval y when r=1, with all eight worlds (r,x,y) ∈ {0,1}³ admissible. Permission is P=x if r=0, otherwise P=y. Reading r and its active approval certifies all eight worlds at cost two. A fixed two-field set {r,x} certifies the four r=0 worlds; {r,y} certifies the four r=1 worlds. The set {x,y} certifies only the four worlds where the approval values agree. Any smaller set is no better. Thus the best fixed set covers 4/8 and an adaptive tree covers 8/8. This proves an existence claim about the constructed mux predicate, not a general expected improvement. Both standalone enumeration and the simulator reproduce it.

## 4. Study design

### 4.1 Development and held-out construction

The development pilot comprises 24 pairs from three artificial families (version-specific report release, dispatch through eligible routes, and registration with receipt state), eight pairs per family. It informed the choice of budget and comparator. Its 48 snapshots and 12 separate controls are not included in the primary denominator.

The confirmatory suite comprises 48 pairs, 24 each from two new families: quorum release (four binary votes meet a threshold in {1,2,3,4}) and capacity reservation (service open and capacity minus committed units at least the request size; admissibility excludes committed units greater than capacity). Each pair shares the action, past state, checkpoint, interruption boundary, resumption text, initial current facts (empty), query catalog and budget. One arm changes one relevant field by one, flipping permission; the other changes only an irrelevant annotation revision, retaining permission. Each family has six pairs per prior-permission × surface-text-level combination. Structural starting states and unordered pivotal edges are unique within each family, but some actual live states recur. Opaque identifiers do not encode labels. Surface text is a design matching factor, not a language-model manipulation.

The protocol and case/source commitment precede outcome execution: freeze commit 09b77a40880045f6c8f85d0ddf90c241635d7a61 and execution implementation 5f1d997d83b9691a21e494a9cc4cd78fb583d0ce. The plan was committed in Git, with fixtures reconstructible from the specified generator; there was no third-party registration, blindness or independent custody. All 17 pinned artifacts and the fixture digest were checked. No case was excluded. The deterministic design audits pair construction against a separate arithmetic specification.

### 4.2 Measures, estimand and controls

The primary outcome Cᵢ is 1 only for a correct definitive allow/block whose certificate the verifier accepts. A correct unsupported guess, a defer or a rejected claim gives zero coverage. The primary estimand is Δ=(n_Aonly − n_Fonly)/96, with family contrasts over 48 snapshots each. Positive in both families is consistent support within the suite; positive pooled but nonpositive in at least one family is mixed; a nonpositive pooled result is no pooled gain. This is the prespecified decision rule, not a significance test. Report four matched cells and the read-cost totals. Also separate raw false allows/blocks, verifier rejection, and allowed cases deferred. No population p-values, confidence intervals, equivalence claims or inference from repeated deterministic runs are justified.

The planned grid crosses 96 snapshots, six policies and five budgets (0–4), giving 2,880 evaluations. Eight separate controls compare unchanged-after-interruption and uninterrupted-with-trusted-current-facts cases at budgets zero and two (96 evaluations). Two observation sensitivities compare fixed, greedy and exact policies across the same snapshots at budget two (576 evaluations): an additional unit-cost query grouping votes A/B or capacity/committed units; and a singleton repricing of quorum threshold or capacity from one unit to two. The 96 outside-budget full-read references complete 3,648 traces. These counts are evaluation records, not independent samples. The original freeze makes these sensitivity analyses planned secondary comparisons; their interpretation and additional recount in stage 32 are post-outcome descriptive synthesis.

## 5. Results

### 5.1 Primary comparison

At budget two, the methods tied on precisely the same 11/96 (11.46%) snapshots at 184 units per policy (1.92 units per case). Both certified one allow and ten blocks. Their matched contrast is zero percentage points in each family and pooled; the prespecified verdict is no pooled gain. Neither policy certified both arms of any of the 48 pairs. Among 48 actually allowed cases, each deferred 47. Among 48 blocked cases each certified 10. Neither policy issued a raw false definitive decision or had a rejected certificate on this grid. This reflects conservatism and a deliberately modeled checker, not an estimate of real-world failure probability.

<!-- BEGIN:primary -->

**Table 1. Primary matched comparison at budget two.**

| Family | N | Both | A only | F only | Neither | A cost | F cost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Quorum | 48 | 2 | 0 | 0 | 46 | 96 | 96 |
| Capacity | 48 | 9 | 0 | 0 | 39 | 88 | 88 |
| Pooled | 96 | 11 | 0 | 0 | 85 | 184 | 184 |

<!-- END:primary -->

### 5.2 Coverage across budgets and development contrast

The development pilot found 22/48 versus 19/48 at budget two and total cost 92 per method. Its three additional greedy certificates were all in dispatch. In contrast, the held-out main comparison does not reproduce that gain. At budget three, greedy has one additional definitive certificate; at four, fixed, greedy and the exact tree tie on coverage. The exact tree often improves costs or coverage in this grid but is not an empirical oracle for the hand-constructed case distribution. Figure 2 displays coverage across all budgets; Table 2 retains costs and the random control.

<!-- BEGIN:grid -->

**Table 2. Certified snapshots / total units, each row N=96.**

| Budget | Fixed | Greedy | Exact tree | Random |
| --- | --- | --- | --- | --- |
| 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| 1 | 8 / 96 | 8 / 96 | 8 / 48 | 0 / 96 |
| 2 | 11 / 184 | 11 / 184 | 12 / 157 | 3 / 192 |
| 3 | 30 / 269 | 31 / 269 | 37 / 261 | 10 / 285 |
| 4 | 68 / 335 | 68 / 334 | 68 / 334 | 27 / 371 |

<!-- END:grid -->

<!-- FIGURE:coverage -->

### 5.3 Evidence-cost diagnosis

For each primary method, 71 of the 85 deferrals (83.5%) have a hindsight cost above two. The other 14 have an affordable sufficient subset conditional on knowing the true world. The 25 affordable cases form a ceiling of 25/96, not an executable policy; the exact prior tree covers 12. This decomposition reconciles 11 certified + 14 affordable but deferred + 71 unaffordable = 96. It shows why greater adaptation alone cannot certify the 71 under the unchanged budget and catalog. Which of the remaining 14 can be recovered by one common policy without hidden facts is a separate optimization problem.

<!-- BEGIN:sensitivity -->

**Table 3. Budget-two certificates / units; last column is hindsight ceiling.**

| Catalog | Fixed | Greedy | Exact tree | Affordable |
| --- | --- | --- | --- | --- |
| Singleton | 11 / 184 | 11 / 184 | 12 / 157 | 25/96 |
| Grouped | 30 / 184 | 30 / 184 | 37 / 189 | 47/96 |
| Repriced | 8 / 96 | 8 / 184 | 8 / 96 | 12/96 |

<!-- END:sensitivity -->

<!-- FIGURE:availability -->

Adding a single grouped query increases both main methods by 19 certificates, to 30/96 (31.25%), with the same 184 aggregate charged units. The exact tree covers 37/96 at 189 units. Repricing a singleton lowers both main coverage counts to 8/96; the fixed policy spends 96 rather than 184 units. These catalog and price changes influence available information, not actual database latency. The comparison is not a general causal ranking of interface design over algorithms. Post-outcome trace inspection finds both main methods first read service status and then capacity as needed in the capacity family; quorum uses vote A and threshold in opposite orders. This is a description of the observed tie, not a new preregistered mechanism test.

### 5.4 Failure controls

Checkpoint replay made 24 false allows among blocked snapshots and 24 false blocks among allowed snapshots. All 96 checkpoint claims at each main-grid budget were rejected for insufficient current evidence, even the 48 raw correct guesses. Always-defer returned 96 verified deferrals per budget, establishing that zero false definitive decisions alone is not useful coverage. On four unchanged controls, fixed and greedy certified none at zero budget and one at budget two. All four uninterrupted trusted-current controls certified without reads. The full-read reference certified all 96 using 528 units, establishing consistency of the fixture and verifier when the information is complete.

## 6. Exploratory transfer to local durable workflows

Certification of a stable state does not by itself authorize an effect at a later time. We therefore separate three operational layers: current proof of eligibility, proof bound atomically to the effect, and evidence about whether a prior effect occurred. The engineering studies reuse artificial contracts and are exploratory; their denominators and outcomes cannot be pooled with the primary suite.

In the transfer study, a five-Boolean-field archive contract permits an inert receipt if the manifest is verified and either the curator approves or the restricted lane is eligible and open. A separate SQLite writer changes zero, one or two fields after certification. The 32 starting states and 16 schedules yield 512 schedules per method and budget; five methods and three budgets give 7,680 traces. At budget four, 160 have initial allow, of which 76 remain eligible and 84 are revoked. Snapshot-only execution commits in all 160 cases, including all 84 revoked; matching row revision is safe in this grid but overly conservative. Matching one inclusion-minimal acquired sufficient subset instead of every old observation recovers four additional valid receipts (64 vs 60) with zero invalid receipts in both variants. Full-predicate evaluation recovers all 76. Proof and insertion share a local write transaction under SQLite isolation [17]. Logical fields inspected are not latency.

The repair study persists observation values and field epochs; triggers advance epochs even when a value changes and returns. On resumption an epoch match validates a retained observation; fresh values and retained evidence share the write transaction with the receipt. Over 20,160 executions across ordinary and restored-value schedules, budgeted repair in the ordinary group recovers 76/76 eligible cases at a cap of three fresh reads versus 64/76 for fresh planning. At equal result quality, exact repair uses 144 fresh reads plus 384 epoch checks versus 340 fresh reads for restart at cap four. With unit value cost and epoch-check cost λ, break-even is λ=196/384≈0.5104. At equal prices the repair proxy is worse (528 vs 340). Initial checkpoint construction, common operations, writes, CPU, locks and I/O are excluded. The price-sensitive result argues against a universal performance claim.

Effect recovery asks a different question: did a provider already commit? In 16 matched schedules per policy, switch-on-timeout leaves zero unresolved but produces five duplicate effects; switching only with proof of absence and permanent retirement leaves five unresolved and no duplicates. Permanent retirement prevents reopening the prior operation under the declared provider contract. A local three-journal recovery-floor experiment improves exact recoveries from 16 to 20 across 27 paired assignments, eliminates four stale recoveries, and refuses seven in each arm. The independently retained trusted pin is essential: a shared rollback of the pin and every recent witness remains indistinguishable from an earlier world.

Finally, rebuilding a missing archive directory from the verified recovery window rather than its entire surviving history preserves isolated recovery in the tested cases. With 255 pinned publications and two later journal entries, selective rebuild copies 359,878 logical bytes versus 18,243,040 for a full copy (98.03% fewer) and recovers revisions 259, 260 and 261 with the original archive offline. The baseline includes a small unrelated fixture file; the result excludes gate bytes and measures logical payload, not time, write amplification or storage devices. Cooperating processes on one Linux host, verified surviving artifacts, external pin and journals, and tested process-exit cuts are essential assumptions. These are engineering demonstrations, not production-scale guarantees.

<!-- BEGIN:engineering -->

**Table 4. Selected exploratory systems results (different units, no pooling).**

| Study | Comparator | Observed outcome |
| --- | --- | --- |
| Commit guard | All evidence vs sufficient vs full predicate | 60 / 64 / 76 of 76 valid |
| Repair, cap 3 | Restart exact vs reuse exact | 64 vs 76 of 76 valid |
| Failover | Timeout vs permanent retirement | 5 vs 0 duplicates of 16 |
| Recovery floor | Without vs with pin | 16 vs 20 exact of 27 |
| Replica rebuild | Full vs selective logical bytes | 18,243,040 vs 359,878 |

<!-- END:engineering -->

## 7. Discussion and limitations

The primary result remains negative despite a constructive witness and positive pilot. A comparator chosen after the pilot and a publicly committed held-out construction strengthen interpretation within the defined suite, but do not show equivalence or that adaptation cannot help elsewhere. Reporting the observed zero contrast is more informative than treating either pilot success or the exact witness as confirmatory evidence. The contrast is finite, paired and descriptive. Repeated live states, two synthetic families, exhaustive small models, uniform planning priors and artificial prices restrict extrapolation. Changing the catalog can change the evidence floor; refining policy can change the selection gap. Both mechanisms warrant separate evaluation in a new protocol rather than recoding the result.

The verifier depends on trustworthy observations, complete admissibility and a shared evaluator; it does not prove authenticity in an untrusted real system. Inconsistency is explicitly rejected, but undisclosed real-world states can still defeat the model. The program does not estimate outcomes in uncertain or dynamically changing snapshots and the primary simulator never executes the action. Our contracts encode simple Boolean predicates; enumeration and exact order/tree planning do not demonstrate scalability. Grouped read price is a fixture-level assumption. A production API may charge or authorize bundled information differently. For deployment, reevaluate both sufficiency and authentication at the effect boundary.

The SQLite experiments do not establish atomicity across unrelated systems, distributed consensus, Byzantine tolerance, real provider semantics, disaster survival, actual performance or correctness under arbitrary power loss. Receipt lookup and new authority remain separate, and unresolved is a valid outcome rather than failure silently discarded. The study considers no human participants, no EEG, and no LLM acting as read policy, verifier or subject. Model stochasticity, prompts, cognitive event segmentation, agent memory quality, and real task success are outside the measured claims.

## 8. Reproducibility, accountability and AI-assisted research

The source and evidence are retained in the ResumeCert repository [18], with the immutable stage-32 evidence baseline 893c223535f131cef55e5159c5bf6aa7432ec55b. The accompanying reviewer guide provides minimal and full reproduction commands, exact evidence paths and acceptance criteria. The closeout inventory covers 31,488 records in three trace streams, 37 result/plan files and 17 pinned freeze inputs; none represents a count of independent observations. Stage 33 prepares the manuscript and figures from existing outcomes without altering the frozen plan, case generator, policies or result files. Standard-library Python 3.12 suffices to rerun the experiments; the optional PDF rendering dependencies are distinct. Artifact availability for reviewers is subject to repository access and the author's licensing decision.

Research and software assistance disclosure: OpenAI Codex via ChatGPT contributed to design and implementation of recovery studies, test and experiment execution, literature retrieval and synthesis, evidence auditing, table/figure preparation and manuscript drafting. These are substantive uses of AI in research, not solely proofreading. The experimental decision policies and verifier are deterministic Python code; no generative model call is made by the experiment runners. AI was used upstream in preparation, which is not the same as a model policy evaluation. The repository records contributions and Git co-author trailers. Detailed session prompts and immutable internal model configurations across all historical stages are not archived in the publication package; exact regeneration of the AI-assisted development process is therefore not claimed. The deterministic artifact, not the assistant session, is the reproducibility target. This disclosure follows the spirit of recent reporting guidance [19]; the responsible human researcher must review all claims, sources, rights and author declarations before submission. No independent review or journal acceptance has taken place.

## 9. Conclusion

ResumeCert makes present-action certification measurable under an explicit observation contract and hard budget. Adaptivity can improve a constructed witness, but the registered greedy-versus-fixed comparison yields identical 11/96 coverage. Evidence insufficiency accounts for most observed deferrals, and query grouping materially changes coverage on the same fixtures. Local engineering experiments illustrate why a valid proof must be bound to the effect and why recovering an effect requires different evidence. The defensible conclusion is conditional: treat current information, definitive proof, action authority and outcome evidence as separable objects, measure uncertainty and cost alongside coverage, and avoid extrapolating from a synthetic suite to deployed agents. Feature expansion is frozen for this research cycle; independent review and any subsequent external validation require a separately scoped decision.

## Acknowledgments and declarations

The researcher records that Dr. Arash Fekri and Dr. Danial Rahimizadeh reviewed the research topic and original proposal; this is not a statement of final manuscript review or institutional endorsement. The project contribution record credits OpenAI Codex for its substantive AI assistance. The author list follows the repository citation file; institutional affiliation, ORCID, funding, competing interests, distribution permissions and final author declarations require confirmation by the accountable researcher. No real people, personal records or production services were evaluated; the experiments operate on artificial cases and temporary local databases.

## References

[1] H. Trivedi et al., “AppWorld: A Controllable World of Apps and People for Benchmarking Interactive Coding Agents,” ACL, pp. 16022–16076, 2024. https://doi.org/10.18653/v1/2024.acl-long.850

[2] J. Chen et al., “AppWorld-UL: Benchmarking Diverse Agent-User Interactions for Tool-Use,” ICML, PMLR 306, pp. 16996–17023, 2026. https://proceedings.mlr.press/v306/chen26eg.html

[3] S. Rabanser et al., “Towards a Science of AI Agent Reliability,” ICML, PMLR 306, pp. 102769–102820, 2026. https://proceedings.mlr.press/v306/rabanser26a.html

[4] K. Bateman et al., “Agent Error Simulator: Fault Injection for Testing Recovery in Agentic Workflows,” IEEE eScience, 2026. https://doi.org/10.1109/eScience70237.2026.00052

[5] A. Deshpande, L. Hellerstein, and D. Kletenik, “Approximation Algorithms for Stochastic Boolean Function Evaluation and Stochastic Submodular Set Cover,” SODA, pp. 1453–1466, 2014. https://doi.org/10.1137/1.9781611973402.107

[6] D. Golovin and A. Krause, “Adaptive Submodularity: Theory and Applications in Active Learning and Stochastic Optimization,” Journal of Artificial Intelligence Research, vol. 42, pp. 427–486, 2011. https://doi.org/10.1613/jair.3278

[7] S. Gao and L. Zhou, “Can Agent Benchmarks Support Their Scores? Evidence-Supported Bounds for Interactive-Agent Evaluation,” arXiv preprint, v1, 2026. https://arxiv.org/abs/2605.10448v1

[8] O. Kraishan, “Loud Failures, Quiet Failures: Fault Detection and Recovery in Tool-Using Language Model Agents,” arXiv preprint, v1, 2026. https://arxiv.org/abs/2610.10062v1

[9] Y. Lyu, Y. Ren, R. Lai, and W. Liu, “From Version Conflicts to Decision Conflicts: Selective Revalidation for Long-Running AI Agents,” arXiv preprint, v1, 2026. https://arxiv.org/abs/2609.08015v1

[10] Z. Chen et al., “Cordon: Semantic Transactions for Tool-Using LLM Agents,” arXiv preprint, v1, 2026. https://arxiv.org/abs/2606.17573v1

[11] H. Lyu et al., “CoAgent: Concurrency Control for Multi-Agent Systems,” arXiv preprint, v2, revised 15 Dec. 2026. https://arxiv.org/abs/2606.15376v2

[12] D. Marla and K. Bhatnagar, “Permission to Retry: A Study of Authorization and Recovery in AI Agent Workflows,” arXiv preprint, v1, 2026. https://arxiv.org/abs/2610.31916v1

[13] Y. Tong, L. Dai, and S. Guo, “AID-Guard: Stateful Authorization for Delegated Agent Effects,” arXiv preprint, v2, revised 15 Dec. 2026. https://arxiv.org/abs/2608.21159v2

[14] J. Rosenblum, J. Dong, P. Chen, and S. Narayanasamy, “Timelock Drive: Isolated Time-Based Defense for Storage Systems,” USENIX OSDI, 2026. https://www.usenix.org/conference/osdi26/presentation/rosenblum

[15] B. A. Nosek, C. R. Ebersole, A. C. DeHaven, and D. T. Mellor, “The preregistration revolution,” PNAS, vol. 115, no. 11, pp. 2600–2606, 2018. https://doi.org/10.1073/pnas.1708274114

[16] E. Pakhomov and E. Nijkamp, “Attributing Agent Failures to Their History Needs an Executed Counterfactual: Toward a Reporting Standard,” arXiv preprint, v1; non-archival IAB workshop, 2026. https://arxiv.org/abs/2611.05650v1

[17] SQLite, “Isolation In SQLite,” technical documentation, accessed 19 Dec. 2026. https://sqlite.org/isolation.html

[18] Y. Abolfathi Roozbahani, “ResumeCert: Budgeted Evidence for Workflow Resumption after External State Changes,” software and evidence, stage-32 commit, 2026. https://github.com/yousofab/resume-cert-bench/commit/893c223535f131cef55e5159c5bf6aa7432ec55b

[19] S. Baltes et al., “Guidelines for empirical studies in software engineering involving large language models,” Empirical Software Engineering, 2026. https://doi.org/10.1007/s10664-026-10922-3
