# ResumeCert research closeout

19 December 2026. Evidence baseline: [stage 31](https://github.com/yousofab/resume-cert-bench/commit/8a93345898ab12b606a9888ae6a898cda166c04c).

## Research question and verdict

Given a fixed pending action after an interruption, which current observations are sufficient to certify allow or block under a hard read budget? The pre-registered comparison of greedy adaptive reads and an optimized fixed order is complete. At budget two, both certified the same 11 of 96 held-out snapshots at 184 read units per policy. The registered conclusion is no pooled gain. This is the primary empirical finding.

Three contributions organize the record.

1. **Formal witness and controlled evaluation.** A constructed eight-world routing problem establishes the existence of an adaptive advantage (8/8 versus 4/8 at two reads). The simulator, independent certificate verifier, matched development pilot and frozen comparison operationalize the question. The pilot showed 22/48 versus 19/48. The held-out contrast was zero. [Witness](../../proof/witness.py) · [Pilot](MATCHED_PILOT_V1.md) · [Registered protocol](CONFIRMATORY_PROTOCOL_V1.md) · [Results and controls](CONFIRMATORY_RESULTS_V1.md).
2. **Evidence-cost diagnosis.** The observational interface and evidence requirements materially constrain achievable coverage. The post-hoc recount below identifies the role of budget and policy, using the existing traces and frozen scope.
3. **Exploratory engineering evidence.** The SQLite studies transfer the certificate to commit-time revalidation, durable evidence, effect recovery and verified archives. The later stages are a chain of controlled engineering experiments with explicit boundary failures. Their results describe the implemented contracts and fixtures.

## Recount of the frozen comparison

The closeout script checks the uncompressed digests and line counts of three trace streams (3,648 confirmatory, 7,680 archive-transfer and 20,160 archive-repair records). It matches the same 96 snapshot identifiers and truth labels across nine budget-two policy conditions, checks recorded decisions and costs, and reconciles the primary contrast with the existing summary. The earlier full reproduction independently verifies the underlying certificates. The closeout also records SHA-256 digests of 37 existing result and confirmatory-plan files.

| Observation regime | Fixed (certificates / units) | Greedy adaptive | Exact tree under uniform prior | Hindsight affordable |
| --- | ---: | ---: | ---: | ---: |
| Singleton, unit cost | 11 / 184 | 11 / 184 | 12 / 157 | 25 / 96 |
| Grouped field read, unit cost | 30 / 184 | 30 / 184 | 37 / 189 | 47 / 96 |
| Unequal field cost | 8 / 96 | 8 / 184 | 8 / 96 | 12 / 96 |

For the primary policies 71 of the 85 deferrals (83.5%) have a minimum sufficient observation cost above budget, even with hindsight. The other 14 cases have affordable sufficient evidence if the true world were already known. Choosing the appropriate evidence without such knowledge is a different constraint. The uniform-prior exact tree is an algorithmic comparator, while the hindsight count is a per-case ceiling. With grouped observations the gain for both main methods is 19 certificates at the same aggregate cost. The exact tree adds one certificate at baseline and seven relative to either main policy in the grouped regime, with the respective costs shown. The sensitivity regimes and this recount are descriptive and post-hoc.

## Engineering evidence and limits

| Layer | Recorded result | Boundary |
| --- | --- | --- |
| [Commit-time evidence](ARCHIVE_TRANSFER_V1.md) | 64 valid, zero invalid receipts using sufficient-evidence revalidation at budget four, versus 60 with all-evidence matching and 76 with full predicate evaluation. | Local SQLite transaction, fixed contract. |
| [Epoch-based repair](ARCHIVE_REPAIR_V1.md) | 76/76 eligible requests versus 64/76 with fresh planning at a cap of three new reads. At equal result quality, the logical cost crossover is 196/384 (about 0.5104) per epoch check per unit value read. | Costs omit timing and common database operations. |
| [Delivery and failover](PROVIDER_FAILOVER_V1.md) | Permanent retirement produced zero duplicates and five unresolved outcomes in 16 schedules. Timeout switching produced five duplicates and zero unresolved outcomes. | Requires durable destination contracts and separates refusal from completion. |
| [Recovery floor](PORTABLE_RECOVERY_FLOOR_V1.md) | Across 27 assignments of journal states, exact recoveries increased from 16 to 20, stale recoveries decreased from four to zero, and seven refused in each arm. | Independent pin, surviving image and at least two valid journals. Shared rollback of the trusted pin remains a boundary control. |
| [Archive replacement](CHECKPOINT_REPLICA_REBUILD_V1.md) | With 255 pinned publications and two later journal entries, selective rebuild copied 359,878 logical bytes versus 18,243,040 for full copy, and individually recovered revisions 259, 260 and 261. | Single Linux host, available verified artifacts and process-failure controls. |

These results are different experimental units. The number of trace records is an artifact inventory. Each study has its own denominators, comparators and declared assumptions.

## Related research through December 2026

Targeted primary-source searches covered state-changing agent tools, recovery, decision revalidation, outcome evidence and artifact evaluation. The following selected papers delimit the research question. The selection is an engineering literature review.

| Source and publication status | Comparison with ResumeCert |
| --- | --- |
| [Chen et al., AppWorld-UL, ICML 2026](https://proceedings.mlr.press/v306/chen26eg.html) | Evaluates diverse interactive agent-user tasks in simulated applications. ResumeCert isolates validity of a fixed pending action. Broader agent task performance remains an external evaluation question. |
| [Bateman et al., Agent Error Simulator, IEEE eScience 2026](https://doi.org/10.1109/eScience70237.2026.00052) | Injects faults in planner-worker-aggregator agent workflows. ResumeCert uses deterministic state and storage faults to examine conditions for admissible resumption. |
| [Rabanser et al., Towards a Science of AI Agent Reliability, 2026 preprint](https://arxiv.org/abs/2602.16666) | Separates reliability dimensions beyond aggregate success. Report coverage, false definitive decisions, cost and unresolved outcomes separately here. |
| [Lyu et al., Selective Revalidation, September 2026 preprint](https://arxiv.org/abs/2609.08015) | Executable justification, selective revalidation and target-side commit binding overlap with the engineering work. The distinguishing experimental question here is budgeted certificate coverage against fixed observation policies over matched snapshots. |
| [Gao and Zhou, Evidence-Supported Bounds, 2026 preprint](https://arxiv.org/abs/2605.10448) | Tracks unknown outcome evidence in interactive-agent scoring. ResumeCert defers when the possible current states disagree on authorization. |
| [Kraishan, Loud Failures, Quiet Failures, October 2026 preprint](https://arxiv.org/abs/2610.10062) | Evaluates explicit and silent tool faults and subsequent model recovery. The present study uses trusted deterministic observation and explicit certificate checking. |
| [ACM SIGCOMM 2026 artifact evaluation](https://conferences.sigcomm.org/sigcomm/2026/artifacts/) | Motivates an inspectable inventory, executable instructions and clearly scoped claims. The current checks are performed by the project, with independent reviewer evaluation remaining a separate milestone. |

## Stopping decision and artifact handoff

The controlled research question has been answered within the registered scope. Freeze feature expansion for this research version. The next academic activity is manuscript synthesis and review, with the negative result retained in the abstract. A model-based read-policy study, additional case families, production integration, real LLM trajectories and multi-host reliability are separately scoped follow-on research questions. The original cases and their freeze commitments stay in the archive.

For reproduction, use Python 3.12 and the [complete workflow](../../.github/workflows/reproducibility.yml). The quick closeout audit reads recorded results. The full workflow reruns the original studies.

```bash
python scripts/verify_freeze.py
python scripts/run_research_closeout.py --check
python -m unittest discover -s tests -v
```

[Audit output](../../results/research_closeout_v1.json) · [Persian summary](RESEARCH_CLOSEOUT_V1_FA.md) · [Citation](../../CITATION.cff) · [Contributors](../../CONTRIBUTORS.md)

Before public research distribution, the maintainer may select a scoped code and data license as described in [repository setup](../REPOSITORY_SETUP.md). The citation identifies the accountable researcher. The contribution record describes AI-assisted software, analysis and drafting.
