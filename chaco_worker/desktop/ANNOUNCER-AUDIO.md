# Chaco Worker announcer audio

The floating panel plays a local audio pack from `public/announcer`. It never
needs an ElevenLabs API key at runtime.

The approved English text is the single source of truth in
`src/announcer-script.json`. The selected default voice is Chaco Officer 02
(`ZTuTLNnqUHlAyq6KhIiH`).

## Generate locally

Set the key only in the current PowerShell session, or put it in the ignored
`chaco_worker/.env` file. Do not put it in a tracked source file or share it
in chat:

```powershell
$env:ELEVENLABS_API_KEY = "your-local-key"
python ..\scripts\generate_announcer_audio.py --dry-run
python ..\scripts\generate_announcer_audio.py
```

An ignored `.env` alternative is:

```text
ELEVENLABS_API_KEY=your-local-key
```

The first command prints all 43 file names and lines without contacting the
service. The second creates MP3 files and updates `public/announcer/manifest.json`.
Existing clips are retained, so rerun with `--overwrite` only after deciding to
replace the whole pack.

## Review and package

Listen to the MP3 files in `public/announcer`, correct any unwanted delivery by
regenerating the affected set, then build the desktop app:

```powershell
npm run build
```

The generated manifest maps every event and line index to a local `/announcer/`
URL. If a complete matching set is unavailable, the panel keeps showing the
English subtitle but does not attempt playback.
