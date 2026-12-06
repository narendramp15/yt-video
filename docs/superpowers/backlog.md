# Backlog: next-plan candidates

Ideas agreed for a future plan. **Not scheduled and not implemented.** When one is picked up, write a design spec under `specs/` first.

---

## B1. Canva-designed thumbnail frame (hybrid thumbnails)

**Added:** 2026-12-06 · **Status:** Not started · **Priority:** Medium

### Problem
`generate_thumbnail` (`yt_video/media/images.py`) makes an AI image and draws the hook text on it with Pillow. It works with no manual steps, but it looks plainer than a designed thumbnail and has no consistent channel branding.

### Proposal (chosen: option B, "hybrid")
Design the branded layout in Canva **once**. Keep generating every thumbnail in code.

1. In Canva, design a 1280×720 frame (border, colour band, logo, text area) and export it as a **PNG with a transparent background**. This export needs Canva Pro; the free trial is enough for a one-time export.
2. Commit the frame as an asset, e.g. `assets/thumbnail_frame.png`.
3. In `generate_thumbnail`, stack three layers: the AI image, the frame (alpha-composited), then the hook text in the brand font and colours, placed in the frame's text area.
4. Turn it on with a new setting such as `THUMBNAIL_FRAME_PATH`. If it is empty or the file is missing, behaviour stays as it is today.

### Acceptance criteria
- With the setting unset, output is unchanged from today, and the existing tests pass.
- With a valid frame set, the output is 1280×720, the frame is composited over the image, and the text stays inside the frame's text area.
- A missing or corrupt frame file logs a warning and falls back to the current thumbnail. It never fails the run.
- The file stays under YouTube's thumbnail size limit (aim for under 2 MB).
- Unit tests cover the fallback, the compositing size, and the text placement.

### Open questions
- Text placement: a fixed box per frame (config), or detect the transparent region?
- Support 2–3 rotating frames, possibly tied to the A/B packaging variants (`prompts/packaging_variants.md`)?
- Brand font file: bundle it in the repo (check the font licence) or read it from settings?

### Fits with other work
- `specs/2026-11-30-topic-faithful-visuals-design.md` keeps the thumbnail AI-generated, with no real photos, and in the same style as the scenes. The frame is a layer over that image, so it doesn't conflict.

### Rejected alternatives (2026-12-06)
| Option | Why not now |
|---|---|
| Canva Autofill API (Connect API) | Canva's docs disagree on the plan it needs: one changelog says Pro, the brand-template docs say Enterprise. It also needs OAuth and a registered developer app. **Revisit** if one fixed layout isn't enough; test Autofill on a Pro account (about 30 minutes) before writing any code for it. |
| Canva connector in Claude | Needs a person to prompt Claude for each thumbnail, so it can't run unattended. |
| Browser automation of the Canva web app | Breaks easily and may break Canva's terms of service. |

### Notes
- Custom thumbnails need a **phone-verified** YouTube channel. The upload (`integrations/youtube.py`) already treats a failed thumbnail as non-fatal.
- References: [Canva Autofill guide](https://www.canva.dev/docs/connect/autofill-guide/), [Connect changelog](https://canva.dev/docs/connect/changelog/), [Brand templates API](https://www.canva.dev/docs/connect/api-reference/brand-templates).
