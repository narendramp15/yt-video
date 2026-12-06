# Topic-faithful visuals — Design

- **Date:** 2026-11-30
- **Branch:** `feat/redesign-v2` (work lands as new commits; branch choice is the builder's)
- **Status:** Builder check done (resolutions in §6.4), awaiting owner approval

---

## 1. Intent

The owner watched a finished video ("Is Rohit Sharma still India's best opener at 39", run `output/runs/2026-11-27_164436`) and found the visuals did not fit the topic. Their requirement, in their words: *if the topic says one thing and the images don't match, it does not make sense.*

Concretely, for **any** topic (cricket, AI, politics, business, entertainment):

1. Every scene image shows the video's real subject, not generic or unrelated imagery.
2. The region and people fit the topic: an India story shows Indian people and places, an AI story shows AI-related imagery.
3. If the video is about a real person, that person is shown at least once.
4. Each image appears while the narration is talking about it.

The examples in this doc (cricket, Rohit Sharma, India) are references only. **Nothing topic-specific may be hard-coded**: every topic-dependent decision comes from the topic and script at run time.

## 2. Evidence (what went wrong in run 2026-11-27_164436)

All of this was reproduced from the saved run.

| # | Cause | Evidence |
|---|---|---|
| E1 | **Scene timing bug** in `yt_video/domain/sync.py` | 5/27 scenes (s5, s6, s8, s9, outro) failed word matching and fell back to a proportional estimate running ~1 scene late, so scene N+1's image played over scene N's narration. Matched scenes also start ~2.5 s early. Details in §6.1. |
| E2 | **Prompts lose the topic** | Scene prompts said "Batter…" without "cricket" (s6, s14, s20, s21), which came back as baseball. "Indian fans" came back with East Asian or European faces (s1, s4, s25). |
| E3 | **A weak provider** | Pollinations ignored prompts (coffee cup for "smartphone in a café", a racetrack for "English county ground"), added a watermark, and returned 503s that left 3 navy placeholders (s3, s15, s19). *Already mitigated:* `.env` now uses `IMAGE_PROVIDERS=cloudflare,pollinations,placeholder` (Cloudflare FLUX.1 schnell, verified working 2026-11-30). |
| E4 | **Nothing checks relevance** | The CLIP check is on by default but `torch` isn't installed. Log: "CLIP unavailable… verification disabled". |
| E5 | **Real people never shown** | No prompt names a person, and AI must not fake one (see anti-goals). |
| E6 | **Conflicting style phrases** | `_POSITION_STYLES` in `media/images.py` rotates framings like "quiet closing frame" or "close-up detail" by position, regardless of scene content. |

A test on 2026-11-30 with Cloudflare used prompts carrying the topic's subject and region ("Indian cricket, India team blue ODI kit, Indian people, India setting"). It produced correct sport, kit and faces in both photo and illustration styles. Sample: `scratchpad/styles/styles_sheet.jpg` (session-local).

## 3. Goals, non-goals, anti-goals

**Goals**

- G1. Scene images appear under the right narration, within ±0.5 s of the scene's first spoken word.
- G2. Every AI scene image carries the video's subject and region, derived per video from the topic and script.
- G3. Images that don't fit the scene or the topic's subject are regenerated; when the check is available, it is logged per run.
- G4. Each person the video is centrally about appears at least once. The source is a real free-licence photo, or a name card if none exists.
- G5. Named real places and events can also use real free-licence photos.
- G6. Every real photo is credited on screen and in the YouTube description.
- G7. The visual style is a setting: `IMAGE_STYLE=illustration` (default) or `photo`.

**Non-goals**

- Paid image models. Possible later; just a provider config change.
- Claude as an image judge (approach B). The check must be swappable so it can be added later, but it isn't built now.
- Real photos in the **thumbnail**. The thumbnail stays AI-generated (owner's choice; it avoids implying endorsement).
- Video clips, maps, charts or stat graphics.
- Per-topic hand-written rules (no "if cricket then…").

**Anti-goals** (failure even if it "works")

- **Showing the wrong person.** Worse than showing no one. On any doubt about identity, use the name card.
- **Using a photo whose licence isn't on the allow-list**, or using one without credit.
- **Making a real person appear to endorse something.** AI-generated realistic likenesses of real people are never requested in prompts.
- **A run failing because Wikimedia/Wikidata is slow or down.** Real photos are best-effort; on any error the scene gets the name card or the AI image.
- **Any new paid spend.** Everything here uses free services or the existing Claude subscription.
- **Hard-coded topic rules.**

## 4. Constraints

- Windows 11, Python via `uv run`, no CUDA GPU. The CLIP check runs on CPU via `uv sync --extra clip` (~2 GB of PyTorch; an install step, not a code change).
- Image chain: Cloudflare FLUX.1 schnell first. Free 10k neurons/day ≈ 500 images; a run uses ~5%. It returns ~1024×1024, which `CloudflareProvider._fit` crops to 16:9.
- The `write_script` LLM call already fails validation sometimes (twice in run 2026-11-27_164436 before falling back), so its output schema must **not** grow.
- Wikimedia API etiquette: send a descriptive User-Agent and keep request volume low. The User-Agent must **not** contain the owner's personal details; use a generic client name.
- Free photo coverage is uneven (checked 2026-11-30, direct category members only):

  | Person | Free photos | Landscape ≥1280 px |
  |---|---|---|
  | Arvind Kejriwal | 78 | 57 |
  | Piers Morgan | 43 | 21 |
  | Jasprit Bumrah | 10 | 3 |
  | Rohit Sharma | 4 (+ ~36 more via search and subcategories) | 0 |
  | Kumar Birla, Mohit Agarwal | 0 | 0 |

  Small and portrait-shaped photos are normal, so fitting them to 16:9 is a core need, not an edge case.
- Licence allow-list: **CC0, Public Domain (PD-\*), CC BY (any version), CC BY-SA (any version), GODL-India**. Everything else is rejected, including NC, ND, "fair use", missing or unknown licences.

## 5. Approaches considered

**How images get checked** (all options share the timing fix, visual profile, prompt anchoring and real photos):

| | A. Local CLIP check (**chosen**) | B. Claude CLI as judge | C. Paid image model |
|---|---|---|---|
| Generator | Cloudflare FLUX (free) | Cloudflare FLUX (free) | Seedream 5.5 or Nano Banana 2.1 |
| Checker | CLIP, already in code (`media/clip.py`) | Claude views each image | CLIP, needed less often |
| Wrong sport or setting | Usually caught | Best | Rarely produced |
| Wrong faces or region | Weak | Good | Rarely produced |
| Cost (1 video a day) | $0 | $0 (subscription) | ~$17–28 a month |
| Risk | 2 GB install | CLI image input unproven; ~28 extra calls per video | Ongoing spend |

**Chosen: A, with the checker behind a small interface** so B can replace it without touching the rest. Reasons: free, mostly existing code, and prompt anchoring (G2) is expected to prevent most mismatches before any check. The owner said: "I am not sure what will look good, we can try what you are suggesting."

**Style:** illustration (default) vs photo-real.
- **Chosen: illustration for AI scenes, real photos for real people and places.**
- Viewers can always tell the genuine photos from the generated scenes.
- AI text glitches ("INDA" on shirts) read as style.
- It avoids YouTube's realistic-synthetic-content disclosure grey area.
- `IMAGE_STYLE=photo` remains available.

**No free photo of a person:** name card over a scene that fits the profile (**chosen**), versus skipping such topics, versus pausing for the owner to supply a photo. A name card keeps the pipeline unattended and still identifies the person.

## 6. Design

### 6.1 Part 1 — Scene timing fix (`yt_video/domain/sync.py`)

Three defects, all confirmed on run 2026-11-27_164436:

1. **A missing anchor word kills the rest of the match** (`_refine_with_words`, lines 95–101). The inner `while` loop consumes the window looking for an anchor that isn't there. Later anchors can then never match. Example: "that's what **we're** doing today three" vs the transcript's "that's what we are doing today three" scores 2/6, below the threshold of 3. Text-to-speech and Whisper routinely change contractions ("we're" → "we are") and numbers ("one" → "1"). **Fix:** a missing anchor is skipped without consuming the window; the following anchors still match in order.
2. **Matched scenes start early.** The candidate is the window *start* `p`, and the earliest `p` whose window contains all anchors can be up to 4 tokens before the real first word. Example: s4 matched at 123.5 s, real start 125.96 s. **Fix:** the scene start is the timestamp of the **first matched anchor token**, not the window start.
3. **The proportional fallback ignores the cold open.** `_scenes_with_text` drops text before the first `[SCENE:…]` marker; in this run that was 63 words (~30 s). The baseline therefore pins `intro` at 0.0 and runs ~1 scene late. **Fix:** the pre-marker text counts in the proportional baseline: it occupies audio time before `intro`, so `intro` no longer starts at 0.

**Acceptance:** a regression test built from this run's real transcript and script (a trimmed fixture under `tests/fixtures/`) shows every scene start within ±0.5 s of its first spoken word:

| Scene | Expected start |
|---|---|
| intro | 32.86 s |
| s4 | 125.96 s |
| s5 | 145.14 s |
| s7 | 186.18 s |
| s8 | 202.9 s |

Scenes whose true start can't be located must still be monotonic and must not precede the previous scene. Existing sync tests must keep passing.

### 6.2 Part 2 — Topic-faithful AI images

**Visual profile (new LLM task `visual_profile`, in the images stage).**
- A separate, failure-tolerant call, like `refine_scene_prompts`. It does **not** extend `ScriptOutput` (see §4).
- **Input:** topic, angle, and the scene narration texts.
- **Output** (new pydantic model `VisualProfile`):
  - `subject`: ≤20 words. Concrete domain nouns: the activity, gear, setting and objects that make the topic recognisable. Must name the domain explicitly (e.g. "cricket", "artificial intelligence").
  - `region`: ≤12 words. People and setting descriptors when the story has a geographic or cultural home (e.g. "Indian people, Indian city streets"). Empty when not applicable.
  - `avoid`: up to 5 commonly confused look-alikes (e.g. "baseball" for cricket), used by the check, not the prompt.
  - `people`: up to 3 `{name, role}` entries. Only real people the video is **centrally** about, not passing mentions. `role` is a short disambiguator, e.g. "Indian cricketer".
  - `places`: up to 3 `{name, kind}` entries. Named real venues, landmarks or events the narration discusses.
- **Persistence:** saved to `<run>/visual_profile.json` and reused on resume.
- **On LLM failure:** a minimal profile with `subject` = topic title and everything else empty. This is logged as a warning, and the run continues.

**Prompt assembly (code-level guarantee, `media/images.py`).**
- Each AI scene prompt is built as: `{scene prompt}. {profile.subject}. {profile.region}. {style tail}`.
- Because code appends the subject and region, the topic is in every prompt even if the LLM rewrite drops it.
- **`refine_scene_prompts` also receives the profile**, and its template (`prompts/refine_scene_prompts.md`) gets one rule: *every prompt names the domain explicitly and never relies on an ambiguous word alone* (e.g. "batter" → "cricket batter").
- **`write_script.md`'s `scene_prompts` rules** get the same sentence. The schema doesn't change.
- **`_POSITION_STYLES` is removed.** Its rotating framings contradict scene content (E6).
- **Intro and outro** keep their short "opening frame" and "closing frame" hints.
- **Negative phrases** that fight the style ("no CGI, no illustration") are removed. FLUX has no negative prompt; those words act as positive tokens.

**Style setting.**
- `IMAGE_STYLE` in settings: `illustration` (default) | `photo`. Each value maps to one style tail defined in code; the builder writes the exact wording.
- The **thumbnail** uses the same style.
- **The image cache key already includes the prompt**, so changing the style invalidates cached images automatically.

**Relevance check (CLIP).**
- `uv sync --extra clip` becomes a documented setup step (README Quick Start and `env.example` comments).
- The check runs behind a small interface (e.g. `RelevanceJudge.score(image, scene_text, profile) -> verdict`), so a Claude-based judge can replace it later.
- **CLIP rejects an image if either holds:**
  - its score against the scene text is below `CLIP_MIN_SCORE` (existing), or
  - it scores higher against any `profile.avoid` term than against `profile.subject` (new domain check).
- Rejected images regenerate with the existing fresh-seed retry (up to 3 attempts, best kept).
- **Region and faces are not reliably checkable with CLIP.** Prompt anchoring is the defence for those. This is a known limit and the trigger for considering approach B.
- **If `torch` is missing:** the run continues, and the stage's summary line says the check was off (today's behaviour). The run summary includes the check's pass rate when it ran.

### 6.3 Part 3 — Real photos of people and places

**New code:**
- A Wikimedia lookup client under `yt_video/providers/photos/` (e.g. `commons.py`).
- A `yt_video/media/real_photos.py` that picks, fits and credits photos.

**Lookup (per person or place in the profile):**
1. Search Wikidata for the name. Accept an entity only if its description matches the profile's `role` or `kind` (e.g. contains "cricketer"). **Ambiguous or no match → no photo** (anti-goal: wrong person).
2. Candidates:
   - the entity's main image (P18), and
   - files in its Commons category (P373), including direct subcategories.
3. Keep only allow-listed licences (§4). Record `artist`, `licence`, `file page URL`.
4. Rank: landscape and ≥1280 px wide first, then by pixel area. P18 is the tiebreak favourite.

**Which scenes get a real photo:**
- **People:** the first scene whose narration mentions the person (full name or surname), plus up to `REAL_PHOTOS_MAX_PER_PERSON - 1` later mentioning scenes. Default 2 in total, never adjacent scenes.
- **Places:** the first mentioning scene only.
- **No photo file is used twice in one video.**
- **Precedence:** a person beats a place in the same scene.
- **Real photos replace the AI image** for those scenes.

**Fitting to the frame:**
- Photos narrower than 16:9 or under 1600 px wide are centred, uncropped, over a blurred, darkened, enlarged copy of themselves filling 1920×1080.
- Shorts reuse scene images as today; the render's vertical crop then applies.

**On-screen text, burned into the image file (render stays unchanged):**
- **Name tag** for people: small, lower-left, e.g. "ROHIT SHARMA".
- **Credit**: small, lower-right, e.g. "Photo: Mike Prince / CC BY 2.0".

**Name-card fallback:**
- If a central person has no usable photo, their first mentioning scene keeps its profile-guided AI image.
- A **name card** is burned on: "NAME · role", larger than the tag and clearly a caption. G4 is then met without a face.

**Credits in the description:**
- The images stage records `photo_credits` (label, subject, artist, licence, file page URL) in its stage data.
- The publish stage appends an "Image credits" section after the existing description and chapters, one line per photo.

**Caching:** downloaded files and their metadata under `output/cache/photos/`, keyed by Commons file title.

**Failure handling:** any network, parse or licence problem for one person or place is logged and treated as "no photo". The images stage never fails because of Part 3.

**Settings (new):**

| Setting | Default |
|---|---|
| `IMAGE_STYLE` | `illustration` |
| `REAL_PHOTOS_ENABLED` | `true` |
| `REAL_PHOTOS_MAX_PER_PERSON` | `2` |

The licence allow-list is a code constant, not a setting.

### 6.4 Decisions settled after the builder check (author's calls, owner may override)

1. **Shorts credits.** The Shorts render's 9:16 centre crop will usually cut off the corner tag and credit, so attribution for Shorts goes in the **Shorts description**: the same "Image credits" lines, for the photos among the Shorts' scene images (currently the first 6, `SHORTS_SCENE_LIMIT`). The `scene_images` data shape doesn't change: one file per scene, no Shorts-specific variant. Real photos are allowed in Shorts.
2. **Which scenes show a person.**
   - The LLM decides; no surname string matching. Each `people` entry in `VisualProfile` also returns `scenes`: the labels where the narration is about that person, including "he", nicknames and other spellings.
   - Code keeps only labels that exist and applies the existing rules: first listed scene plus up to `REAL_PHOTOS_MAX_PER_PERSON - 1` more, non-adjacent, no photo reuse.
   - **If `scenes` is empty or invalid,** the person goes on the first scene after `intro`, so G4 can't fail silently.
   - The on-screen name is the matched Wikidata entity's label. For the name card it's the profile's `name`.
3. **Ordering.**
   - The relevance check runs **only on AI images**, never on real photos.
   - Name cards are burned onto the **final accepted** AI image, after retries.
   - Tag and credit are burned onto real photos after fitting.
4. **No real names in AI prompts (code guard).** Prompt assembly replaces each `profile.people` name (and surname, as a whole word) with that person's `role` before the prompt reaches the image chain. This applies whatever the script or refine LLM wrote, and in both styles. `IMAGE_STYLE=photo` is otherwise just a different style tail. The README notes that `photo` style may need YouTube's altered/synthetic-content disclosure.
5. **Sync regression fixture.**
   - Commit a trimmed fixture under `tests/fixtures/sync/` from run 2026-11-27_164436: the long script text (from `run.json` → `write_script.long_script`) and the word list from `*_transcript.json`.
   - The content is the owner's own published narration, so it's fine to commit.
   - Trim to the fields `word`, `start`, `end`.
   - **Hard assertions:**
     - the five starts in §6.1, each within ±0.5 s;
     - monotonic order across all scenes;
     - no scene starting before its previous scene.
   - The 63-word cold open comes from the script fixture itself.
6. **Profile freshness.** `visual_profile.json` stores a SHA-1 of the inputs (topic + angle + long script). On a mismatch it is regenerated, so a re-written script never reuses stale people or places.
7. **Check reporting.**
   - Wrap the existing `ClipVerifier` in the new `RelevanceJudge` interface; reshaping it is fine.
   - Images stage data gets a `relevance` field: `{"enabled": bool, "checked": n, "passed_first_try": n, "regenerated": n, "kept_best_below_threshold": n}`.
   - The same numbers go in one INFO log line.
8. **Licence matching.**
   - The source of truth is Commons `extmetadata.LicenseShortName`, case-insensitive and normalised by dropping whitespace and hyphens. Accept when it starts with `cc0`, `pd` / `publicdomain`, `ccby` (which also covers `ccbysa`), or `godl`.
   - **Reject anything containing `nc` or `nd`** as a licence element.
   - **Unknown or missing → reject**, even if the file sits in a public-domain category.

### 6.5 Data flow (images stage, after this change)

```
script + topic ─► visual_profile (LLM, cached in run folder)
                    │
scene texts ───────►├─► refine_scene_prompts(+profile) ─► AI prompts (+subject +region +style tail)
                    │                                        └─► ImageChain ─► relevance check ─► regenerate if rejected
                    └─► people/places ─► Wikidata/Commons lookup ─► licence filter ─► fit + tag + credit
                                                         └─(none)─► name card on the AI image
                    ─► scene_images + photo_credits (stage data) ─► render / publish (credits section)
```

## 7. Testing

- **Unit tests, offline, with fakes**, matching the project's existing style (`tests/unit`, `tests/providers`):
  - sync regression from the real fixture (§6.1);
  - prompt assembly always contains subject, region and style tail;
  - profile fallback on LLM error;
  - licence filter (allow-list in, NC/ND/unknown out);
  - entity disambiguation rejects role mismatches;
  - scene selection (first mention, max per person, no adjacency, no reuse);
  - the fit/blur output is exactly 1920×1080;
  - credits text in the description;
  - Part 3 failures never raise out of the stage.
- **One live test** (deselected by default, like `tests/live/test_images_live.py`) against real Wikidata/Commons for a well-covered person.
- **Manual acceptance (owner):** one full run with `--no-upload`, with a contact sheet of all scene images reviewed against the script.

## 8. Success criteria

On a fresh `--no-upload` run on any topic:

1. Every scene starts within ±0.5 s of its first spoken word, verified by the replay script approach used in §2.
2. On the contact sheet, no scene image shows a different domain from the topic. For people and setting, images fit the profile's region.
3. Each person in `profile.people` appears at least once, as a credited real photo or a name card.
4. The description contains an "Image credits" line for every real photo used.
5. The run costs $0 in image spend.

## 9. Left to the builder

- Exact style-tail wording for `illustration` and `photo`, and the prompt sentences added to the two templates.
- The CLIP domain-check details beyond the rule in §6.2. Thresholds may be tuned on the 2026-11-30 sample images.
- Wikidata disambiguation heuristics beyond "description must match role/kind", and the subcategory depth limit (≥1).
- Blur radius, darkening, fonts and sizes for the tag, credit and name card. Match the existing lower-third look in `media/render.py`.
- Module and class names, and how `photo_credits` is threaded to the publish stage.
- Whether Part 1 lands as its own commit or PR first (recommended: yes, it's independent).
