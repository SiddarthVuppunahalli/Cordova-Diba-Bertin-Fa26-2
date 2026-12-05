# Meeting Log Book — CMPE 295A

**Project:** Verified Code-Change Awareness for AI-Assisted Software Teams
**Team:** Dhruv Verma · Anurag Bodapally · Siddarth Vuppunahalli · Shubham Baid
**Project Advisor:** Bertin Cordova Diba
**Course Instructor:** Prof. Jerry Gao

Meeting records covering **Workbook 1 → Workbook 2** (submission: December 2026).

**Project resources**
- [Abstract versions (Google Drive)](https://drive.google.com/drive/folders/188CRtjxIplUySTPhnxh9UzOlGY29cpUk?usp=sharing) — every draft and revision of the abstract
- [Shared working doc](https://docs.google.com/document/d/1TOybmzXKISLafO4h4UUBEd6wmVYEWW1DAyPc77wV7UI/edit?tab=t.w61wv9ea0kaf) — related-work reading list and each member's findings on the papers they read, the real-world scenario enumeration, and each member's abstract pitfalls write-up
- [Shared working doc — repository analysis tab](https://docs.google.com/document/d/1TOybmzXKISLafO4h4UUBEd6wmVYEWW1DAyPc77wV7UI/edit?tab=t.jvmv86yfccn0) — repository claims and merge-conflict scenarios mined from public GitHub projects
- [Shared working doc — meeting notes](https://docs.google.com/document/d/1TOybmzXKISLafO4h4UUBEd6wmVYEWW1DAyPc77wV7UI/edit?tab=t.9yq1f8fb6g2k) — meeting notes, including the model-selection table

Required cadence:
- **Advisor meetings** (team + project advisor): ≥1 every two weeks
- **Team-only meetings** (students only): ≥1 every week

## Conventions

- One file per meeting: `YYYY-MM-DD-advisor.md` or `YYYY-MM-DD-team.md`
  (two of the same type on one day: `YYYY-MM-DD-team-2.md`).
- Structure follows the course-provided template verbatim — see [`TEMPLATE.md`](./TEMPLATE.md).
  To start a new note, copy `TEMPLATE.md` to `YYYY-MM-DD-team.md` or `YYYY-MM-DD-advisor.md`.
- **Commit each note within 24 hours of the meeting.** Git timestamps are the only
  evidence a grader has that notes were posted promptly. One commit per meeting.
- Stable IDs make action items traceable across notes:
  `AI-YYYYMMDD-NN` (action item), `D-YYYYMMDD-NN` (decision).
  **Every action item opened in §4 is closed in a later note's §1 carry-over table.**

## Cadence Tracker

| Week | Dates | Team-Only | Advisor | Notes |
|---|---|---|---|---|
| W1 | 2026-08-31 → 2026-09-06 | [09-01](./2026-09-01-team.md) · [09-03](./2026-09-03-team.md) · [09-04](./2026-09-04-team.md) · [09-06](./2026-09-06-team.md) | [09-02](./2026-09-02-advisor.md) | Kickoff, direction set with advisor, abstract submitted and resubmitted after instructor feedback |
| W2 | 2026-09-07 → 2026-09-13 | [09-12](./2026-09-12-team.md) | — (not due until 2026-09-16) | Findings on all assigned papers in; plan to mine real merge conflicts from public GitHub repositories |
| W3 | 2026-09-14 → 2026-09-20 | [09-15](./2026-09-15-team.md) | [09-16](./2026-09-16-advisor.md) | Repository analyses pooled and classified into five conflict categories; plan to recreate them on a Marketplace fixture presented to the advisor and endorsed; advisor marked the two-semester split — 295A scope/research/architecture, 295B build |
| W4 | 2026-09-21 → 2026-09-27 | [09-26](./2026-09-26-team.md) | — (not due until 2026-09-30) | Conflict categories ranked by priority and complexity; integration validation failure treated as a common fourth layer; five-stage process flow drafted. Planned 09-22 team meeting not held (member obligations); owner split deferred to 09-30 |
| W5 | 2026-09-28 → 2026-10-04 | [09-29](./2026-09-29-team.md) · [09-30](./2026-09-30-team.md) | [09-30](./2026-09-30-advisor.md) | PostgreSQL and JSON manifest chosen; demo scenarios presented to advisor, who asked for an architecture and component deep dive before the next advisor meeting; priority/complexity ranking reworded with the advisor on the call; Workbook 1 finalized and submitted |
| W6 | 2026-10-05 → 2026-10-11 | [10-08](./2026-10-08-team.md) | — (not due until 2026-10-14) | Workbook 1 presentation prep |
| W7 | 2026-10-12 → 2026-10-18 | [10-13](./2026-10-13-team.md) · [10-18](./2026-10-18-team.md) | [10-14](./2026-10-14-advisor.md) | Chapter 5 review on 10-13; advisor to-do list on 10-14, including the benefit metric (Dhruv Verma absent); status round on 10-18 |
| W8 | 2026-10-19 → 2026-10-25 | [10-22](./2026-10-22-team.md) | — (not due until 2026-10-28) | Workbook 2 prep and chapter split |
| W9 | 2026-10-26 → 2026-11-01 | [10-28](./2026-10-28-team.md) | ⚠️ none — team confirmed there was no advisor meeting between 10-14 and 11-06 | Workbook polished 10-28, submitted 10-29, presented 10-30 |
| W10 | 2026-11-02 → 2026-11-08 | [11-05](./2026-11-05-team.md) · [11-06 before](./2026-11-06-team.md) · [11-06 after](./2026-11-06-team-2.md) | [11-06](./2026-11-06-advisor.md) | Benefit-metric approach presented; workflow-orchestrated architecture; mock-up due 2026-11-30. The 10:19 and 12:01 team meetings were Google Meet; the advisor meeting was Zoom. Anurag Bodapally missed only the meeting after the advisor |
| W11 | 2026-11-09 → 2026-11-15 | [11-09](./2026-11-09-team.md) · [11-13](./2026-11-13-team.md) | — (the 11-13 meeting was team-only on Google Meet, not the advisor meeting planned on 11-06) | Agent directory reviewed again; verification-agent architecture deep dive; architecture for the other agents noted. 11-13 was 60 minutes |
| W12 | 2026-11-16 → 2026-11-22 | [11-19](./2026-11-19-team.md) | ⚠️ none — due about 2026-11-20 after the 11-06 advisor meeting; next advisor meeting was 12-04 | Deliverable confirmed; demo lab run set up only on Campus Marketplace; dry test of locally hosted models on a scripted contract-divergence scenario |
| W13 | 2026-11-23 → 2026-11-29 | [11-23](./2026-11-23-team.md) | — (still outstanding from 11-06; held 2026-12-04) | Worked on the other conflict classes. Google Meet, 60 minutes |
| W14 | 2026-11-30 → 2026-12-06 | [12-03](./2026-12-03-team.md) | [12-04](./2026-12-04-advisor.md) | 12-03 discussed presenting the prototype. Advisor meeting on Zoom, 14:00–14:45 PT |

Legend: `—` = not due this week · `⚠️` = missed, with reason in Notes

## Open Action Items (rolling)

Still open after the 2026-12-04 meeting.

| ID | Action | Owner | Due | Status | Opened in |
|---|---|---|---|---|---|
| AI-20261106-11 | Review the agent documentation and record ambiguities in `open_questions.md` | Dhruv Verma, Siddarth Vuppunahalli | 2026-11-09 | In progress — `agent/` reviewed at [11-13](./2026-11-13-team.md) | [11-06 after](./2026-11-06-team-2.md) |
| AI-20261106-08 | Define the 295A prototype scope: what must be finished by 2026-11-30 | All | 2026-11-30 | In progress — deliverable confirmed at [11-19](./2026-11-19-team.md) while building the demo | [11-06 advisor](./2026-11-06-advisor.md) |
| AI-20261106-07 | Compare LangSmith and LangFuse for traceability and token spend | Siddarth Vuppunahalli | not set | Open | [11-06 advisor](./2026-11-06-advisor.md) |
| AI-20261106-06 | Put future meetings on the calendar with Zoom links, and invite Bertin Cordova Diba | Siddarth Vuppunahalli | not set | Open | [11-06 advisor](./2026-11-06-advisor.md) |
| AI-20261106-05 | Compare free third-party options for compacting a repository into a graph, and document the choice | Shubham Baid | not set | Open | [11-06 advisor](./2026-11-06-advisor.md) |
| AI-20261106-04 | Build a pictographic mock-up of system flow, agents, and data movement | Dhruv Verma | next advisor meeting | Open | [11-06 advisor](./2026-11-06-advisor.md) |
| AI-20261106-02 | Identify third-party workspace-compaction services that produce a repository graph or summary | Dhruv Verma | not set | Open — overlaps AI-20261106-05 | [11-06 before](./2026-11-06-team.md) |
| AI-20261106-01 | Build the Hugging Face model-selection table; identification and verification share one row | Dhruv Verma | not set | In progress — draft shortlist table presented 2026-11-06; locally hosted models dry-tested on 2026-11-19 | [11-06 before](./2026-11-06-team.md) |
| AI-20261105-08 | Generate the agile contribution board and the Gantt chart from the meeting logs | Dhruv Verma | after AI-20261105-01 | Open | [11-05](./2026-11-05-team.md) |
| AI-20261105-07 | Write up system-level architecture decisions, focused on data processing | Anurag Bodapally | not set | Open | [11-05](./2026-11-05-team.md) |
| AI-20261105-05 | Deep-dive the verification agent and build a first hybrid prototype | Shubham Baid | not set | In progress — verification-agent architecture deep-dived at [11-13](./2026-11-13-team.md) | [11-05](./2026-11-05-team.md) |
| AI-20261105-04 | Share the 2026-11-05 night notes with Anurag Bodapally | Dhruv Verma | 2026-11-06 | Open | [11-05](./2026-11-05-team.md) |
| AI-20261105-03 | Record and transcribe the models follow-up | Dhruv Verma, Shubham Baid, Siddarth Vuppunahalli | 2026-11-05 night | Open — not logged as its own meeting; Anurag Bodapally was not attending | [11-05](./2026-11-05-team.md) |
| AI-20261105-01 | Update the meeting notes in the repo, including dates and cadence | Dhruv Verma | 2026-11-05 | Open | [11-05](./2026-11-05-team.md) |
| AI-20261014-03 | Write the justification for the architecture choices | Anurag Bodapally | not set | In progress — presented at the 2026-11-06 advisor meeting; write-up is AI-20261105-07 | [10-14](./2026-10-14-advisor.md) |
| AI-20261013-08 | Research and explore the classification approach discussed on 2026-10-13 | Siddarth Vuppunahalli | not set | Open | [10-13](./2026-10-13-team.md) |
| AI-20261013-07 | Share the generated 2026-10-13 meeting notes | Siddarth Vuppunahalli | not set | Open | [10-13](./2026-10-13-team.md) |
| AI-20261013-05 | Share the shared-memory research-baseline project (likely DVOS and Data Vault 2.0) | Shubham Baid | not set | Open | [10-13](./2026-10-13-team.md) |
| AI-20261013-04 | Pitch conflict-analyzer learning functionality to Bertin Cordova Diba | All | 2026-10-14 | Open | [10-13](./2026-10-13-team.md) |
| AI-20261013-03 | Select the queuing service for the integration pipeline | All | not set | Open | [10-13](./2026-10-13-team.md) |
| AI-20261013-02 | Define conflict scoring and the risk criteria | All | not set | Open | [10-13](./2026-10-13-team.md) |
| AI-20261013-01 | Bring Chapter 5 discussion points to the advisor meeting | All | 2026-10-14 | Open | [10-13](./2026-10-13-team.md) |
| AI-20260930-01 | Deep-dive the architecture and finalize each component | All — by component (D-20260930-05) | 2026-10-14 | In progress — verification-agent deep dive and notes on the other agents at [11-13](./2026-11-13-team.md) | [09-30 advisor](./2026-09-30-advisor.md) |
| AI-20260930-03 | Prototype Git observation and define the developer-agent interface | Anurag Bodapally | 2026-10-09 | Open | [09-30 team](./2026-09-30-team.md) |
| AI-20260930-04 | Define the API, evidence, verification and database contracts | Dhruv Verma | 2026-10-09 | Open | [09-30 team](./2026-09-30-team.md) |
| AI-20260930-05 | Convert the conflict taxonomy into positive and negative test scenarios | Shubham Baid | 2026-10-09 | In progress — other conflict classes worked on at [11-23](./2026-11-23-team.md) | [09-30 team](./2026-09-30-team.md) |
| AI-20260930-06 | Select the first notification interface and replay scenario | Siddarth Vuppunahalli | 2026-10-09 | Open | [09-30 team](./2026-09-30-team.md) |
| AI-20260916-01 | Finalize model-selection criteria and pick the top 5 models | Dhruv Verma (assigned 2026-10-14; originally All) | before next advisor meeting | In progress — draft shortlist presented 2026-11-06; locally hosted models dry-tested 2026-11-19 | [09-16](./2026-09-16-advisor.md) |
| AI-20260916-02 | Refine the initial idea into a finalized architecture | All | before next advisor meeting | In progress — verification-agent deep dive and notes on the other agents at [11-13](./2026-11-13-team.md) | [09-16](./2026-09-16-advisor.md) |
| AI-20260916-03 | Work out the multi-part agent implementation | Anurag Bodapally, Dhruv Verma, Siddarth Vuppunahalli | before next advisor meeting | In progress — verification-agent deep dive and notes on the other agents at [11-13](./2026-11-13-team.md) | [09-16](./2026-09-16-advisor.md) |
| AI-20260916-06 | Reverse engineer a situation per conflict category and create a demo | All | before next advisor meeting | In progress — contract-divergence dry test at [11-19](./2026-11-19-team.md); other conflict classes at [11-23](./2026-11-23-team.md) | [09-16](./2026-09-16-advisor.md) |
| — | Fork Campus Marketplace and freeze a `lab-baseline` SHA | Dhruv Verma | before next advisor meeting | In progress — demo lab run set up only on Campus Marketplace (D-20261119-01) | [09-15](./2026-09-15-team.md) |
| AI-20260906-08 | Write the novelty-versus-prior-work comparison | Anurag Bodapally, Dhruv Verma | carried forward | Open | [09-06](./2026-09-06-team.md) |
| AI-20260906-09 | Assign owners for topics 7 and 8 | All | carried forward | Open | [09-06](./2026-09-06-team.md) |

Closed in this correction: AI-20261013-06 (overtaken; the advisor meeting was the next day, 2026-10-14),
AI-20261014-01 and AI-20261014-08 (restated as AI-20261105-02, then done — the approach was presented on 2026-11-06),
AI-20261105-09 (same presentation; no request to expand the metric is recorded),
AI-20261014-04 (restated as AI-20261105-05), AI-20261014-05 (restated as AI-20261105-06, then continued as AI-20261106-07),
AI-20261014-06 and AI-20261014-07 (restated as AI-20261105-08), AI-20261014-02 (done — six-architecture evaluation discussed 2026-11-06),
AI-20261022-01 and AI-20261022-02 (Workbook 2 submitted 2026-10-29, presented 2026-10-30),
AI-20261106-13 (Anurag Bodapally attended 2026-11-09),
AI-20261106-09 (advisor meeting held 2026-12-04, Zoom, 14:00–14:45 PT),
AI-20261106-10 (agent-documentation branch, including the architecture diagrams, is on main).
Deferred to testing in CMPE 295B: AI-20261106-12 (event-driven versus workflow-orchestrated control). The separate-course reflection memo was left out.
September closes remain in the September notes.

## Related-Work Reading List

Two papers per member. Items 7–9 are **topic areas** to survey, not single papers.

| # | Paper / topic | Owner | Status |
|---|---|---|---|
| 1 | [AgenticFlict: A Large-Scale Dataset of Merge Conflicts in AI Coding Agent Pull Requests on GitHub](https://arxiv.org/pdf/2604.03551) | Dhruv Verma | Read — source of the 27.67% figure in the abstract |
| 2 | [Governed Shared Memory for Multi-Agent LLM Systems](https://arxiv.org/abs/2606.24535) (June 2026) | Anurag Bodapally | Read |
| 3 | [Collaborative Memory](https://arxiv.org/abs/2505.18279) | Anurag Bodapally | Read — findings posted 2026-09-09 |
| 4 | [How Much Coordination Gain Is Real?](https://arxiv.org/abs/2606.20695) | Shubham Baid | Read by Dhruv Verma / Anurag Bodapally in the pre-2026-09-04 push — confirm whether Shubham Baid still needs to cover it |
| 5 | Owhadi-Kareshk, Nadi, Rubin (2019), *Predicting Merge Conflicts in Collaborative Software Development* | Dhruv Verma | Read |
| 6 | Brindescu, Ahmed, Leano, Sarma (ICSE 2020), *Planning for Untangling: Predicting the Difficulty of Merge Conflicts* | Shubham Baid | Read — findings posted 2026-09-09 |
| 7 | *Topic:* follow-up work on social + technical features | Unassigned | Not started |
| 8 | *Topic:* failure attribution — bears on the replay/attribution direction, and on evaluation methodology either way | Unassigned | Not started |
| 9 | *Topic:* speculative execution and branch prediction | Siddarth Vuppunahalli | Surveyed — findings posted 2026-09-09 |
| 10 | [Cost-Aware Speculative Execution for LLM-Agent Workflows](https://arxiv.org/abs/2606.07846) | Siddarth Vuppunahalli | Read — findings posted 2026-09-09 |

Findings go in the [shared working doc](https://docs.google.com/document/d/1TOybmzXKISLafO4h4UUBEd6wmVYEWW1DAyPc77wV7UI/edit?tab=t.w61wv9ea0kaf).

## Decisions Log

| ID | Decision | Date | Note |
|---|---|---|---|
| D-20260901-01 | Explore Shubham Baid's proposed direction: coordination between developers each running their own AI coding agent | 2026-09-01 | [09-01](./2026-09-01-team.md) |
| D-20260901-02 | Carry two candidate directions into the first advisor meeting | 2026-09-01 | [09-01](./2026-09-01-team.md) |
| D-20260902-01 | Pursue the shared-context pre-merge coordination direction | 2026-09-02 | [09-02](./2026-09-02-advisor.md) |
| D-20260902-02 | Novelty bar: a few important SE innovations, and they must be evident | 2026-09-02 | [09-02](./2026-09-02-advisor.md) |
| D-20260902-03 | Intelligence/gating layer is optional and researchable, not a committed deliverable | 2026-09-02 | [09-02](./2026-09-02-advisor.md) |
| D-20260902-04 | Human approval stays in the loop for agent-initiated cleanup | 2026-09-02 | [09-02](./2026-09-02-advisor.md) |
| D-20260903-01 | Submit the Direction 1 abstract by Siddarth Vuppunahalli and Anurag Bodapally | 2026-09-03 | [09-03](./2026-09-03-team.md) |
| D-20260903-03 | Each member reads 1–2 related-work papers for the core idea (breadth over depth) | 2026-09-03 | [09-03](./2026-09-03-team.md) |
| D-20260904-01 | Locked final pitch structure and speaker split | 2026-09-04 | [09-04](./2026-09-04-team.md) |
| D-20260906-02 | Back the need with the 27.67% AI-agent merge-conflict figure | 2026-09-06 | [09-06](./2026-09-06-team.md) |
| D-20260906-03 | Scope tracked artifacts to commits, branches, uncommitted diffs, interface changes, test results | 2026-09-06 | [09-06](./2026-09-06-team.md) |
| D-20260906-04 | Rename project to "Verified Code-Change Awareness for AI-Assisted Software Teams" | 2026-09-06 | [09-06](./2026-09-06-team.md) |
| D-20260906-05 | Frame the mechanism as an evidence gate rather than a merge queue | 2026-09-06 | [09-06](./2026-09-06-team.md) |
| D-20260906-06 | Evaluate on reconstructed integration failures: time-to-notice and rework | 2026-09-06 | [09-06](./2026-09-06-team.md) |
| D-20260906-07 | Revise the existing Direction 1 abstract rather than write a new one | 2026-09-06 | [09-06](./2026-09-06-team.md) |
| D-20260906-08 | Revise live on the call as a full team; only final sign-off async in group chat | 2026-09-06 | [09-06](./2026-09-06-team.md) |
| D-20260912-01 | Ground scenario enumeration in real merge conflicts mined from public GitHub repositories | 2026-09-12 | [09-12](./2026-09-12-team.md) |
| D-20260912-02 | Use AI coding assistants to analyze repository git histories | 2026-09-12 | [09-12](./2026-09-12-team.md) |
| D-20260912-03 | Search for conflict types beyond the abstract, to broaden scope | 2026-09-12 | [09-12](./2026-09-12-team.md) |
| D-20260912-04 | Claim repositories in the shared doc before analyzing; document all work there | 2026-09-12 | [09-12](./2026-09-12-team.md) |
| D-20260912-05 | Team check-in 2026-09-15 before the 2026-09-16 advisor meeting | 2026-09-12 | [09-12](./2026-09-12-team.md) |
| D-20260915-01 | Adopt five primary groups as the classification of the mined corpus | 2026-09-15 | [09-15](./2026-09-15-team.md) |
| D-20260915-02 | Record every incident as cause + interaction scope + outcome | 2026-09-15 | [09-15](./2026-09-15-team.md) |
| D-20260915-03 | Mark change overlap and coordination/timing as small-repo-characteristic; coordination/timing subject to change | 2026-09-15 | [09-15](./2026-09-15-team.md) |
| D-20260915-04 | Present three recurring use cases to the advisor, with the five-group table as backing | 2026-09-15 | [09-15](./2026-09-15-team.md) |
| D-20260915-05 | Recreate the conflict categories on a codebase we can all run; large repos are problem definition, not evaluation | 2026-09-15 | [09-15](./2026-09-15-team.md) |
| D-20260915-06 | Use a Campus Marketplace clone/fork frozen at `lab-baseline` as the replay fixture | 2026-09-15 | [09-15](./2026-09-15-team.md) |
| D-20260915-07 | Four scripted lab tasks scored across four conditions (no feed / file overlap / ungated / gated) | 2026-09-15 | [09-15](./2026-09-15-team.md) |
| D-20260916-01 | Categorized corpus and recreate-on-a-fixture plan accepted as the project's direction | 2026-09-16 | [09-16](./2026-09-16-advisor.md) |
| D-20260916-02 | Architecture is a multi-part agent system: per-developer agent above each coding agent, coordinated by an orchestrator | 2026-09-16 | [09-16](./2026-09-16-advisor.md) |
| D-20260916-03 | Role-based shared context, enforced by a verification agent | 2026-09-16 | [09-16](./2026-09-16-advisor.md) |
| D-20260916-04 | Rank conflict categories by complexity and priority before building; stay open to changing them | 2026-09-16 | [09-16](./2026-09-16-advisor.md) |
| D-20260916-05 | Each category must be reverse-engineered on a real repo and demonstrated | 2026-09-16 | [09-16](./2026-09-16-advisor.md) |
| D-20260916-06 | 295A = scope, problem definition, research, architecture (iterative); 295B = building. A prototype by end of 295A is welcome but not required — consolidation is the bar | 2026-09-16 | [09-16](./2026-09-16-advisor.md) |
| D-20260916-07 | Campus Marketplace is the starting-point fixture; other codebases stay open as findings justify | 2026-09-16 | [09-16](./2026-09-16-advisor.md) |
| D-20260926-01 | Priority/complexity ranking: contract divergence 1, dependency propagation 2, change overlap 3, integration validation failure 4, coordination and timing 5 (subject to removal) | 2026-09-26 | [09-26](./2026-09-26-team.md) |
| D-20260926-02 | Integration validation failure is a common fourth layer checked across the other three, not an independent root cause | 2026-09-26 | [09-26](./2026-09-26-team.md) |
| D-20260926-03 | Five-stage pipeline: identification → validation before shared memory → scoring → notification → suggested action generation | 2026-09-26 | [09-26](./2026-09-26-team.md) |
| D-20260929-01 | PostgreSQL with JSONB columns for the shared-context store; MongoDB rejected | 2026-09-29 | [09-29](./2026-09-29-team.md) |
| D-20260929-02 | Local agents push context as a structured JSON manifest of metadata and evidence references — no raw source code | 2026-09-29 | [09-29](./2026-09-29-team.md) |
| D-20260930-01 | Spend the two weeks until the next advisor meeting on an architecture and component deep dive | 2026-09-30 | [09-30 advisor](./2026-09-30-advisor.md) |
| D-20260930-02 | Priority/complexity ranking reworded with the advisor on the call so it describes each category accurately | 2026-09-30 | [09-30 advisor](./2026-09-30-advisor.md) |
| D-20260930-03 | Workbook 1 chapter ownership — one named member does the final synthesis of each chapter | 2026-09-30 | [09-30 team](./2026-09-30-team.md) |
| D-20260930-04 | Detector order: change overlap first; contract divergence is the target detector for the 2026-12-04 demonstration; integration check planned for 295B | 2026-09-30 | [09-30 team](./2026-09-30-team.md) |
| D-20260930-05 | Prototype component ownership, one set of components per member | 2026-09-30 | [09-30 team](./2026-09-30-team.md) |
| D-20260930-06 | Architecture recorded in Workbook Ch5: layered, service-oriented, pipe-and-filter core; verification both local and central so raw code stays private | 2026-09-30 | [09-30 team](./2026-09-30-team.md) |
| D-20261014-01 | To-do split at the advisor meeting, including a metric of the app's benefit owned by Dhruv Verma. Dhruv Verma was absent | 2026-10-14 | [10-14](./2026-10-14-advisor.md) |
| D-20261022-01 | Workbook 2: Chapters 5–6 to Dhruv Verma (sequence diagram) and Anurag Bodapally (data ER diagram); Chapter 7 to Shubham Baid and Siddarth Vuppunahalli | 2026-10-22 | [10-22](./2026-10-22-team.md) |
| D-20261105-01 | Base benefit metric is integration-test pass rate on scripted failures, under normal communication, no communication, and with the harness | 2026-11-05 | [11-05](./2026-11-05-team.md) |
| D-20261105-02 | Second metric is token usage with and without the harness, including rework and this application's own usage | 2026-11-05 | [11-05](./2026-11-05-team.md) |
| D-20261105-03 | Verification agent is hybrid: deterministic checks first, LLM only when those checks cannot decide | 2026-11-05 | [11-05](./2026-11-05-team.md) |
| D-20261105-04 | 2026-11-06 advisor meeting covers the metric approach, not final results | 2026-11-05 | [11-05](./2026-11-05-team.md) |
| D-20261105-05 | Contribution tracking and the Gantt chart are not required for 2026-11-06 | 2026-11-05 | [11-05](./2026-11-05-team.md) |
| D-20261106-01 | Identification and local verification sit together in the developer-workspace layer | 2026-11-06 | [11-06 before](./2026-11-06-team.md) |
| D-20261106-02 | Choose models from Hugging Face leaderboards, not vendor marketing. Qwen and Mistral were the candidates named | 2026-11-06 | [11-06 before](./2026-11-06-team.md) |
| D-20261106-03 | For now, feature functionality comes ahead of hosting privacy, so hosted models are allowed | 2026-11-06 | [11-06 before](./2026-11-06-team.md) |
| D-20261106-04 | For the prototype, this product does not generate code fixes; they go to the developer's local coding agent | 2026-11-06 | [11-06 before](./2026-11-06-team.md) |
| D-20261106-05 | Repository structure is compacted into a knowledge graph by a third-party service | 2026-11-06 | [11-06 before](./2026-11-06-team.md) |
| D-20261106-06 | Prototype targeted for the end of November | 2026-11-06 | [11-06 before](./2026-11-06-team.md) |
| D-20261106-07 | Smaller models for local tasks, more intensive models for detection and scoring; cloud APIs stay open; proof of concept aimed at one or two Hugging Face models. The table shown is a wider draft shortlist | 2026-11-06 | [11-06 advisor](./2026-11-06-advisor.md) |
| D-20261106-08 | Proof of concept notifies and supplies context for fixes, and does not generate code | 2026-11-06 | [11-06 advisor](./2026-11-06-advisor.md) |
| D-20261106-09 | 295A prototype may be a pictographic mock-up, due 2026-11-30; real-time code comparison waits until 295B | 2026-11-06 | [11-06 advisor](./2026-11-06-advisor.md) |
| D-20261106-10 | Architecture is workflow-orchestrated agents, not a single-agent React loop and not a manager/sub-agent hierarchy | 2026-11-06 | [11-06 advisor](./2026-11-06-advisor.md) |
| D-20261106-11 | Repository compaction may use a third-party API when it is free, and the choice goes in the project report | 2026-11-06 | [11-06 advisor](./2026-11-06-advisor.md) |
| D-20261106-12 | Adopt Shubham Baid's agent-documentation structure and branch setup | 2026-11-06 | [11-06 after](./2026-11-06-team-2.md) |
| D-20261106-13 | Use a third-party service to build the repository graph of entities, classes, and methods | 2026-11-06 | [11-06 after](./2026-11-06-team-2.md) |
| D-20261109-01 | The agent directory is the common starting point for the agent work framework | 2026-11-09 | [11-09](./2026-11-09-team.md) |
| D-20261119-01 | The demo lab run is set up only on Campus Marketplace | 2026-11-19 | [11-19](./2026-11-19-team.md) |
| D-20261119-02 | The dry test runs models hosted locally on a scripted contract-divergence scenario | 2026-11-19 | [11-19](./2026-11-19-team.md) |
