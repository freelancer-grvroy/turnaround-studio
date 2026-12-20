# How Turnaround Studio Works (a beginner's guide to harnesses)

This is the story of the project, written for someone new to AI "harnesses" and "agents". Read it top to bottom once, then use Part 9 as a recipe for your own harness projects.

---

## 1. The problem

You make ~10 concept-art sheets a day: character turnarounds (front and back views) and weapon studio shots. Doing it by hand in a chat window means:

- You retype long prompts every time and forget details (no bipod, no sling, 3/4 angle...).
- The image model drifts: a missing suppressor, a cropped muzzle, a leftover US flag, the wrong angle.
- You are the quality checker, and you re-prompt by trial and error.

**Goal:** drop reference images in a folder, say what you want in one line, and get a checked, finished image, with a record of what happened.

## 2. The idea: a harness

An AI model on its own is like a talented freelancer with no process. A **harness** is the process around the model: the checklist, the review step, the retry rules, the paper trail. The model does the creative work; **plain code** controls the order of steps and decides when to stop.

Three words you will keep hearing:

| Term | Plain meaning |
|---|---|
| **Model** | One AI brain you call with an API (text in, text or image out). |
| **Agent** | A model that decides its own next steps and uses tools. Flexible, less predictable. |
| **Harness** | Code that runs models in a fixed, repeatable workflow. Predictable, testable. |

This project is mostly a **harness** (fixed steps in Python), with a thin **agent** layer on top (the `/turnaround` skill, which chats with you and fills in a config).

The core pattern is a loop: **Plan -> Act -> Critique -> Refine**.

## 3. Architecture at a glance

```
You: drop refs in jobs/<asset>/refs/  +  run  /turnaround jobs/<asset> "notes"
 |
 v
LAYER 1  The Skill (SKILL.md)          <- the chatty "agent" part
 |  - looks at the refs folder
 |  - asks ONLY the questions you did not already answer
 |  - writes jobs/<asset>/job_config.json
 |  - runs the harness
 v
LAYER 2  The Harness (scripts/, plain Python)   <- deterministic part
 |
 |   PLAN      planner.py    model: gemini-4-neon
 |      reads refs + config + prompt templates
 |      -> reference_spec.json  (what the refs actually show)
 |      -> prompt.txt           (the final generation prompt)
 |
 |   ACT       generator.py  model: gemini-3-pro-image
 |      refs + prompt -> v1.png
 |
 |   CRITIQUE  critic.py     model: gemini-3.6-flash
 |      image + spec + checklist -> PASS/FAIL per rule
 |      (Python, not the model, decides the severity)
 |
 |   REFINE    harness.py    (no model, just if/else)
 |      pass          -> copy to final.png, done
 |      SOFT failure  -> surgical edit of the previous image
 |      HARD failure  -> start over, with "don't repeat this" memory
 |      3 attempts max -> stop and hand to a human
 v
Outputs: reference_spec.json, prompt.txt, v1..vN.png, audit_log.json, final.png
```

### Why two layers?
- The **skill** is flexible: it understands "night mountain base, swap to DDM4" and asks smart follow-ups. But chat is unpredictable.
- The **harness** is rigid: same inputs, same steps, every time. It is the part you can test and trust.
- Plain `python scripts/harness.py <job>` works without any AI CLI. The skill is a convenience, not a dependency.

### Why three different models?
Each job has a different price and skill need:
- **Planner:** strong reasoning and vision, text out (reads refs, writes a spec).
- **Image model:** the expensive one, only used for drawing.
- **Critic:** judges images; cheaper model, since it runs every attempt.
Model names live in `.env`, so you can swap one without touching code.

## 4. What is in the repo

| Path | What it is |
|---|---|
| `.agents/skills/turnaround/SKILL.md` | The skill: interview rules and how to run the harness. Copied byte-for-byte to `.claude/skills/...` and `.gemini/antigravity/skills/...` so every CLI finds it. |
| `prompts/modules.yaml` | Reusable prompt building blocks (weapon in hands, holstered sidearm, studio backdrop, negatives). |
| `prompts/environments.yaml` | Background presets (night/day mountain base, snowy outpost) + lighting. |
| `prompts/critic_checklists.json` | The exam: yes/no rules per pipeline (A, B, C, D), each marked HARD or SOFT. |
| `scripts/utils.py` | Shared helpers: load `.env`, load images, save the generated image. |
| `scripts/planner.py` | PLAN stage. |
| `scripts/generator.py` | ACT stage (first draw + surgical edits). |
| `scripts/critic.py` | CRITIQUE stage + the deterministic severity logic. |
| `scripts/ui.py`, `scripts/ui.html` | Local browser form: interview, per-job model choice, run button and live log. |
| `scripts/harness.py` | The loop, config validation, exit codes, audit log. |
| `scripts/test_harness_offline.py` | Tests that need no internet and cost nothing. |
| `jobs/` | Your local work area. Git-ignored: refs and renders never get pushed. |
| `examples/pistol_studio/` | A real working sample you can copy. |
| `.env` / `.env.example` | Secrets and model names. `.env` is git-ignored; the example is a safe template. |
| `TODO.md` | The improvement backlog. |

## 5. The four pipelines

- **A: Character Direct.** One 3:2 sheet: front 3/4 view left, back 3/4 view right, same character, same scale, feet visible.
- **B: Character Staged.** Extract backpack, build base character with empty holster, then add loadout. (Only a single-pass version exists today.)
- **C: Weapon Studio.** One weapon on a white-grey sweep at a set 3/4 angle. Hands and backgrounds removed.
- **D: Firearm Catalog.** Like C, plus two spare mags (one full, one empty), loose rounds, and a "[Name] Platform" header.

## 6. The key design decisions (and why)

1. **Prompts are assembled from modules, not typed.** You never forget "no bipod" because the harness only includes the bipod module when you ask for it. Fixes "stale boilerplate bleed".
2. **A `reference_spec.json` is the single source of truth.** The planner writes down what the refs actually show (firearm type, suppressor color, magazine). The critic later checks the image against *this*, not against its memory.
3. **The critic returns structured JSON.** Machine-readable answers (`PASS`/`FAIL` per rule) so code can act on them. Free text cannot drive an `if` statement.
4. **Severity is decided by Python, not the model.** Each rule is marked HARD or SOFT in the checklist file. If the critic says "SOFT" for a HARD rule, the code overrides it. If the critic forgets to grade a rule, that rule counts as a FAIL. *Never let the model grade its own homework without a hard-coded rule behind it.*
5. **Two kinds of failure, two kinds of fix.**
   - SOFT (small miss, e.g. leftover flag): edit the existing image; everything else stays locked.
   - HARD (structural, e.g. cropped feet): editing rarely rescues it, so regenerate from scratch with a "previous failure memory" note.
6. **A circuit breaker.** Max 3 attempts, then stop and show a human. Loops without a cap burn money forever.
7. **An audit log.** Every attempt (prompt, verdict, image path) is saved, so you can see *why* something passed or failed.
8. **Exit codes mean something.** `0` pass, `1` gave up after retries, `2` bad input, `3` out of API credits, `4` model provider unavailable, `5` daily budget cap reached. Each run also writes `usage.json` (tokens, images, estimated cost) and caches the plan so repeat runs don't pay for the planner twice. Scripts and CI can react to them.
9. **Validate before spending.** The harness rejects a bad config (unknown pipeline, Pipeline D without a caliber) before any paid call.
10. **`--dry-run`.** Runs only the planner so you can inspect the plan for almost nothing.

## 7. Assumptions we made

- You have a Google AI Studio API key on a **billed** project (the free tier has no image quota).
- Python 3.11+ (we run 3.14), and the `google-genai` SDK.
- The model names in `.env` exist on your key. (They did not all: see callouts.)
- Reference images show the *identity* of the gear. They do not dictate the camera angle (unless you choose `pose_matched`).
- A flash-lite model is a good enough critic. **This is not yet proven** (see Evals).
- The CLIs (Claude Code, Gemini, Antigravity, Copilot) all read `SKILL.md` from their own folder. Only the file layout is verified, not each CLI.
- `jobs/` is private; the repo is public, so only code, prompts and one sample are published.

## 8. Callouts: what went wrong and what we learned

| What happened | Cause | Lesson |
|---|---|---|
| `429 RESOURCE_EXHAUSTED` on first dry run | Free-tier key: quota 0 for the planner model and all image models. A Google AI Pro app subscription does not cover the API. | Check API billing and quotas **first**. Probe with a one-line call before building on a model. |
| Critic model `gemini-flash-lite` returned 404 | The name in our spec did not exist on the key. | List available models (`models.list()`) instead of trusting names from docs or chat. |
| Prompt was short and dropped important rules | The planner "summarized" our templates. | Tell models explicitly to keep wording **verbatim** when exactness matters. |
| Planner tried to strip the background and tattoos | Vague instruction about "strip items". | Define precisely what a field means and what it must NOT include. |
| First pistol render was a flat side profile, not 3/4 | I set `perspective: pose_matched` (copy the reference's angle) and the reference was a side view. The critic also passed it, because its rule said "unless pose-matched" and it never saw the requested angle. | Two bugs in one: wrong config, and a critic missing context. **Give the critic the same requirements the generator got.** |
| Handgun with rifle-flavored template | The 3/4 templates talk about stocks and scopes. | Templates written for one case leak into others; tell the planner to adapt. |
| A one-off SSL error | Network blip. | Real runs need retries with backoff (on the TODO list). |
| Question "is my key leaking if the repo is public?" | n/a | Before pushing, check: `.env` ignored, never in history, no key pattern in any commit. Rotate any key that was ever exposed. |

## 9. Evals: how we know it works (and what we do not know)

An **eval** is a way to measure whether the system does its job. We have three layers:

1. **Offline tests (`test_harness_offline.py`), free and fast.** Models are replaced with fakes. They check the plumbing: severity rules, retry order (HARD -> regenerate, SOFT -> edit), image loading, config validation, that all three `SKILL.md` copies are identical. They answer "is my code correct?", not "are the pictures good?".
2. **The critic's checklist (runtime eval).** Every generated image gets graded on the rules for its pipeline. The per-rule results are in `audit_log.json`.
3. **Human eyeballs.** You looked at the render and noticed "it's not 3/4". That was the only thing that caught the angle bug. Human review is still the ground truth.

**What is not proven yet (be honest about this):**
- The critic has only ever seen good images. We never tested that it *fails* a bad one. A critic that always says PASS looks perfect and is useless. First TODO item: feed it known-bad images.
- Pipelines A, B and D, the SOFT edit path and the HARD regenerate path, have not run live.
- `/turnaround` has not been launched in each CLI.

## 10. How to build your own harness (the recipe)

1. **Write the job in one sentence.** Inputs in, finished artifact out.
2. **Do it by hand a few times.** Note every mistake you correct. Those become checklist rules.
3. **Pick the loop.** Plan (understand inputs) -> Act (produce) -> Critique (grade) -> Refine (fix or stop).
4. **Put code in charge, models in the seats.** Models produce and judge; Python orders the steps, caps retries, decides severity.
5. **Force structured output** (JSON schema) wherever code reads the answer.
6. **Write the checklist as yes/no rules** with a HARD/SOFT label. Vague rules ("looks good") get vague grades.
7. **Make the source of truth a file** (like `reference_spec.json`) that both the producer and the grader read.
8. **Give the grader everything the producer was given**, plus the requirements.
9. **Add guardrails:** retry cap, input validation, dry-run mode, meaningful exit codes, an audit log.
10. **Test the plumbing offline** with fakes. Then run one cheap live test.
11. **Test the grader with bad examples**, not just good ones.
12. **Keep secrets out of git** (`.env` ignored, `.env.example` committed) and check history before going public.
13. **Keep a TODO and a known-gaps list.** A harness improves by turning every failure into a new rule or test.
14. **Add the chatty layer last** (the skill). It is only a friendly way to fill in the config and press go.

## 11. Glossary

- **Reference (ref):** an example image you give the model.
- **Prompt template/module:** a reusable chunk of prompt text with `{placeholders}`.
- **Structured output:** forcing the model to answer in strict JSON.
- **Surgical edit:** change only the broken part of an image, lock the rest.
- **Circuit breaker:** a hard stop after N failed tries.
- **Dry run:** do the cheap first stage only, to inspect the plan.
- **Audit log:** a saved record of every step and decision.
- **Eval:** a test that measures output quality, not just code correctness.
- **HARD / SOFT failure:** structural problem (redo) vs small problem (patch).
- **Skill (`SKILL.md`):** a text file that teaches an AI CLI a repeatable task.

## 12. Where to go next

Open `TODO.md`. Start with the critic stress test: it is the single best way to learn what an eval really is.
