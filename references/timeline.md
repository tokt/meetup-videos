# Timeline and commands

The scripts need Python 3, FFprobe, and an FFmpeg build with libx264, AAC encoding, and the drawtext filter. Run the commands from any directory, using the path to this skill's `scripts/meetup.py`.

```sh
python3 /path/to/meetup-video/scripts/meetup.py inspect /path/to/media
python3 /path/to/meetup-video/scripts/meetup.py contact /path/to/source.mp4 review/overview.jpg --step 90 --count 20
python3 /path/to/meetup-video/scripts/meetup.py contact /path/to/source.mp4 review/handoff.jpg --start 41:20 --step 2 --count 12
python3 /path/to/meetup-video/scripts/meetup.py render timeline.json review --preview-seconds 20
python3 /path/to/meetup-video/scripts/meetup.py render timeline.json delivery --jobs 2
```

Use `inspect --nearby` if recordings are stored directly in the media folder's parent. Inspect matches by name and metadata before selecting a camera file. Contact sheets label source times to the nearest whole second below the sample. Before a full render, use targeted contact sheets or a playback clip to check late slide changes and the final cut.

## Example timeline

Paths are relative to the JSON file. Absolute paths also work. Times are seconds or strings such as `"42:01.25"`. All edit decisions use the **recording's** clock. The renderer places cuts on a 24 fps timeline.

```json
{
  "title": "Cloud Native Meetup | May 2026",
  "group": "Cloud Native Meetup",
  "date": "May 14, 2026",
  "event_url": "https://ocgroups.dev/cncf/group/example/event/example",
  "description": "Two talks recorded at the May Cloud Native meetup.",
  "video": "camera.mp4",
  "links": [
    {"label": "Speaker deck", "url": "https://example.org/slides"}
  ],
  "talks": [
    {
      "title": "First talk",
      "speaker": "First Speaker",
      "start": "1:12.50",
      "end": "27:40",
      "crop": [720, 140, 520, 420],
      "slides": [
        {"at": "1:12.50", "image": "slides/01.png"},
        {"at": "3:20", "image": "slides/02.png"},
        {"at": "23:45", "image": null}
      ],
      "hide_camera": [["9:10", "9:16"]],
      "chapters": [{"at": "3:20", "title": "Architecture"}]
    },
    {
      "title": "Second talk",
      "speaker": "Second Speaker",
      "start": "29:05",
      "end": "54:38",
      "slides": [{"at": "29:05", "image": "slides/second-01.png"}]
    }
  ]
}
```

- Enter each kept range in source order. The first frame of each range becomes a chapter. Use another range for an internal cut when the content calls for it.
- Enter slide changes in order. An image stays visible until the next change. Use `null` to go back to the full room shot for a live demo or missing slide. The full room shot also fills the time before the first slide.
- Crop coordinates are `[x, y, width, height]` in source pixels. Use even values. Omit the crop to use the whole source frame in the inset. Hide the inset only while a slide is visible.
- The camera file supplies audio by default. For a separate synchronized recording, add `"audio": "mic.wav"` and optionally `"audio_offset_seconds": 2.5`. A positive offset means source video time 0 corresponds to that time in the audio file. Verify sync near both ends before rendering.
- The preview keeps the opening of each talk. The full render writes `meetup.mp4` with embedded chapters and `youtube.txt` with paste-ready metadata. The text includes a chapter list when at least three entries can each run for ten seconds. For a new version of existing outputs, use `--replace` or a different output folder. The hidden cache reuses unchanged video sections.

## Prepare slide images

For a PDF, run `pdftoppm -scale-to 1728 -png deck.pdf slides/page` after creating the `slides` directory. For HTML, render the deck in a local browser at a fixed 16:9 viewport with speaker notes closed. Check that the page order, theme, and visible text match the footage. The script accepts one still image per slide state. Record the screen separately for a future event if builds, animations, or demos matter.
