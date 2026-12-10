# skills

Agent skills for engineering work where correctness matters more than speed.

Each skill is a `SKILL.md` with YAML frontmatter. The `description` is the only
part a model sees before deciding whether to open the file, so it is written as
*when to reach for this* rather than *what this is*.

## Install

```sh
npx skills@latest add cassandre60/skills
```

Or copy the folder you want into wherever your agent reads skills from
(`.claude/skills/`, `.agents/skills/`, …).

## Skills

<!-- SKILLS:START -->
| Skill | Use it when |
|---|---|
| **[agent-proof-codebase](./skills/agent-proof-codebase/SKILL.md)** | Build, audit, and work inside codebases whose deterministic gates (invariant specs, property/model/differential/crash-consistency tests, mutation testing, fail-to-pass bug-fix proof, ratchets, protected referee files, red-team corpus) make any accepted change high-signal even from weak or sloppy AI agents. Use whenever the user wants to harden a repo against low-quality or AI-generated code, design CI quality gates, make tests that can actually fail instead of checkbox tests, audit test-suite strength, set up mutation testing, write invariants or a SPEC, add performance budgets or ratchets, prepare a project for release with rigorous verification, stop agents from gaming tests, or asks for bulletproof, antifragile, or "premium quality" code. Also use when a repo already has SPEC.md, GATES.md, or .gates/ and you are asked to change it. |
| **[asbplayer-compatibility](./skills/asbplayer-compatibility/SKILL.md)** | Repair or produce video files so they play reliably in ASBPlayer (and other strict H.264 players). Use when a video is "not playing", "won't open", "has no subtitles", or plays wrong in ASBPlayer, when converting MKV/WebM/AVI to ASBPlayer-playable MP4, when hardening a batch of videos for a low-end Android device, or when an encoded output is silently truncated, has no subtitle track, wrong H.264 profile, or no faststart. Covers the Constrained Baseline 3.0 + AAC + mov_text + faststart invariants, CPU libx264 and GPU NVENC variants, gentle resource use (nice, sequential, capped threads, atomic output), duration/profile/decode verification, and safe batching. Known-good ffmpeg reference included. |
| **[autonomous-improvement](./skills/autonomous-improvement/SKILL.md)** | A toolbox of falsifiable improvement passes for a codebase — docs reconciliation, spec-vs-code audit, mutation testing, adversarial test audits, flake hunting, defect repair, fuzzing, measured performance, security scans, oracle-guarded simplification, and focused audit lenses such as mapping implicit state machines. The first cycle adapts to the repo (cheap foundation passes, then a ranked menu the owner picks from) instead of applying a prebuilt formula; mutation testing is one tool among many. Use when asked to "improve the repo", "audit the tests", "find weak or flaky tests", "reconcile docs with the code", "remove dead code safely", "find the implicit state machines in my app", or when "tests pass but I don't trust them". Keep-alive fleet machinery is elective (vm/ci environments or an explicit owner ask). Do not use for feature work, unguarded refactors, or one-off bugfixes. |
| **[cliproxy-integration](./skills/cliproxy-integration/SKILL.md)** | Wire an OpenAI-compatible AI gateway (CLIProxyAPI / OmniRoute / any /v1 gateway) into OpenCode and Codex CLI correctly - discover real model IDs instead of guessing, register providers that resolve, source model limits instead of inventing them, attribute models to their upstream, and diagnose the gateway errors that block model selection. Use whenever someone asks to add models to OpenCode, connect OpenCode or Codex to a gateway/proxy/relay, fix "unknown provider for model", "model_not_found", 401/403 from an upstream gateway, missing models in the /model picker, wrong context/output limits, model routing or credential-pool behaviour, quota/429 exhaustion on pooled accounts, or WARP/proxy egress setup for API traffic. |
| **[context-optimization](./skills/context-optimization/SKILL.md)** | Measure where an agent's per-turn context tokens go and cut what the machine owns — bill one model turn's fixed cost (skill catalog, instruction baseline files, harness catalogs, tool declarations, date/env tail) from any capture source, then prove every saving with a fresh successful capture. Levers — park or prune skills, compress instruction files, remove duplicates, pick lite model/thinking variants, keep the cacheable prefix stable. Sources — CLIProxyAPI request-log captures (find captures, verify the logging switch, render a readable transcript/system-prompt/raw bundle), raw OpenAI-compatible request/response JSON pairs from any gateway or session log, or already-rendered system-prompt and transcript Markdown. Use when someone asks why a trivial prompt costs 15K tokens or 40 seconds, which skills or instructions dominate context, how to trim agent context and prove the saving, where CLIProxyAPI logs are, why logging-to-file is not capturing request bodies, how to read a v1-chat-completions or error-v1-chat-completions capture, how to extract a system prompt or model reply from proxy logs, or how to diagnose request-log, auth-dir, and management log settings. |
| **[fork-upstream-sync](./skills/fork-upstream-sync/SKILL.md)** | Track, audit, filter, and synchronize changes from an upstream repository into a fork with a machine-readable negative ledger and 0-token deterministic pre-filtering. Use whenever working in a git fork, syncing updates from parent/upstream repos, backporting upstream commits or PRs, triaging upstream diffs, setting up automated weekly upstream alerts, or when an agent keeps re-auditing already-rejected upstream changes due to state amnesia. |
| **[mobile-app-to-web-demo](./skills/mobile-app-to-web-demo/SKILL.md)** | Port a real mobile app into an interactive demo embedded in a web page, generated from the app's own code so it cannot drift. Use when a user wants a site to show a working demo of their mobile app (Android/iOS/Flutter/React Native), complains the demo "doesn't look like the app", or asks to embed the real app in a website. |
| **[phone-debugging](./skills/phone-debugging/SKILL.md)** | Diagnose a phone that will not connect, transfer files, charge, pair, or talk to Linux desktop tools — especially Android USB/MTP, ADB, fastboot, Bluetooth, Wi-Fi, and desktop integration. Use when the phone is missing from Thunar, Dolphin, or another file manager, `lsusb` sees it but no volume mounts, `gio mount` fails with "Unable to open MTP device", `mtp-detect` reports the USB interface is busy, `adb devices` shows `unauthorized` or no device, charging is unreliable, Bluetooth pairing fails, or KDE Connect, LocalSend, scrcpy, or a hotspot cannot be discovered. |
<!-- SKILLS:END -->

## What the first two have in common

Both were written after getting the thing wrong, and both say so.

`mobile-app-to-web-demo` shipped a hand-written HTML re-implementation of a Flutter
app. It loaded fast, it passed every test, and it was still wrong — because a
re-implementation is a *second* implementation of the app, so every fix is
whack-a-mole and no release ever tells you the demo has drifted. The skill's spine
is that decision, and the traps section is scar tissue in the order it was hit.

`agent-proof-codebase` exists for the same species of failure one level up: an
agent that optimises the reward it can see. It writes the test and the
implementation, the test passes, and success is reported. Every gate in it exists
to make that path fail.

## Layout

<!-- LAYOUT:START -->
```
skills/
  agent-proof-codebase/
    SKILL.md
    LICENSE
    README.md
    assets/     # 11 files
    references/ # 13 files
    scripts/    # 9 files
    tests/      # 1 file
  asbplayer-compatibility/
    SKILL.md
    scripts/ # 1 file
  autonomous-improvement/
    SKILL.md
    CHANGELOG-v2.md
    LICENSE
    README.md
    SPEC.md
    assets/     # 6 files
    docs/       # 2 files
    evals/      # 149 files
    examples/   # 2 files
    fleet-ops/  # 19 files
    references/ # 11 files
    scripts/    # 43 files
    tests/      # 23 files
  cliproxy-integration/
    SKILL.md
    FIELD-NOTES.md
    README.md
    TROUBLESHOOTING.md
    references/ # 8 files
    scripts/    # 4 files
    tests/      # 1 file
  context-optimization/
    SKILL.md
    FIELD-NOTES.md
    README.md
    references/ # 3 files
    scripts/    # 3 files
    tests/      # 7 files
  fork-upstream-sync/
    SKILL.md
    LICENSE
    README.md
    assets/  # 1 file
    scripts/ # 1 file
    tests/   # 1 file
  mobile-app-to-web-demo/
    SKILL.md
  phone-debugging/
    SKILL.md
```
<!-- LAYOUT:END -->

References are split out so a model loads one concern when it reaches that step,
instead of carrying every detail in the entrypoint.

## History

Each of these was its own repository. One place to install from and one place to
keep conventions consistent beats a repo per skill — and keeping them apart means
two copies drift, which is the exact failure `agent-proof-codebase` exists to
prevent.

Skills that stay private keep their own repo. Nothing is duplicated here, so
there is no second copy to drift and no visibility change nobody asked for.

## Licence

MIT. The skills here were developed independently; the `SKILL.md` frontmatter
convention (`name` + trigger-rich `description`) follows the widely used Agent
Skills format.
