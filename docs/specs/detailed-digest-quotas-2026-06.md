# Spec — Detailed digest with category quotas (2026-06)

## Problem
The digest selected items by score with a 1-per-kind floor (`_take_diverse_items`),
so on a news-heavy feed the brief was ~1 email + a wall of Google News, and HN /
GitHub-releases never surfaced. Tyler wants: a guaranteed 3–5 emails **and** 3–5
news stories, news pulled from *all* sources, and each item narrated in depth (not
one-liners) — episode "as long as the material warrants."

## Design
Three additive, default-off config fields on `BriefingConfig`:
- `news_quota` (int, default 0) — reserve up to N news slots.
- `email_quota` (int, default 0) — reserve up to N email slots.
- `detail_level` (`brief` | `detailed`, default `brief`).

**Selection** (`planner._select_digest_items`): when either quota > 0, route to
`_select_quota_items`:
1. `_take_top_kind_diverse(items, "news", news_quota)` — pass 1 takes the top item
   from each distinct source (cross-source coverage), pass 2 fills the quota with
   the next-highest. Same for `"email"`.
2. Fill remaining slots up to `max_items` with **other** kinds only
   (calendar/tasks/manual/…) by score — news & email are *capped* at their quotas
   so the brief stays balanced (3–5 / 3–5), not a news wall.
3. Returns fewer than a quota only when the pool is smaller ("at least 3 unless
   there's nothing else").

**Narration** (`planner.render_episode_markdown`, `detail_level` param): in
`detailed` mode, inject a directive to cover each item in a substantive paragraph
(what happened / specifics / why it matters), favor detail over brevity, no length
cap — while keeping the existing anti-padding rule.

Tyler's `briefing.toml`: `news_quota=5`, `email_quota=5`, `detail_level="detailed"`,
`max_items=14` (fits 5+5 + a couple personal/manual items).

## Trade-offs
- Episode grows ~2:15 → ~5–9 min: more edge-tts synth time (free) + a slightly
  larger gpt-4o-mini script call (pennies/day). Accepted.
- News capped at `news_quota` even on a big news day (by design — balance). Bump the
  quota to widen.

## Testing strategy (per CLAUDE.md hybrid policy)
- **Pure-logic selection (TDD):** quota caps news at N despite a larger pool;
  email guaranteed N despite lower scores; news spans all distinct sources; thin
  pool returns what exists (floor behavior); other-kind item fills a remaining slot.
- **Prompt contract:** `detailed` injects the depth directive; `brief` does not.
- Defaults (quota 0 / brief) leave existing digest behavior unchanged — covered by
  the pre-existing digest/selection tests staying green.
