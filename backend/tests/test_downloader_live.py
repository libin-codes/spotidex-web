import re
from pathlib import Path

import pytest
from mutagen.id3 import ID3
from mutagen.mp3 import MP3

from app.models import TrackModel
from app.services.downloader import _resolve_youtube_id, download_track

pytestmark = pytest.mark.live


def test_live_resolve_youtube_id(test_track_model: TrackModel) -> None:
    video_id = _resolve_youtube_id(test_track_model)

    assert isinstance(video_id, str)
    assert len(video_id) == 11, f"Expected 11-char YouTube ID, got: {video_id}"
    assert re.match(r"^[a-zA-Z0-9_-]{11}$", video_id), f"Invalid YouTube ID format: {video_id}"


def test_live_download_track_and_metadata(
    test_track_model: TrackModel, temp_download_dir: str
) -> None:
    progress_records: list[float] = []

    def on_progress(percent: float) -> None:
        progress_records.append(percent)

    # Perform real download and conversion with yt-dlp + ffmpeg into isolated temp directory
    download_track(test_track_model, temp_download_dir, on_progress)

    # 1. Progress Hook Assertions
    assert len(progress_records) > 0, "No progress updates were dispatched"
    assert progress_records[-1] == 97.0, (
        f"Expected final progress 97.0, got: {progress_records[-1]}"
    )
    assert any(0.0 < p <= 97.0 for p in progress_records), "Expected intermediate progress updates"

    # 2. File Creation Assertions
    mp3_files = list(Path(temp_download_dir).glob("*.mp3"))
    assert len(mp3_files) == 1, f"Expected exactly 1 mp3 file, found: {len(mp3_files)}"
    mp3_file = mp3_files[0]

    assert mp3_file.name == "Effullmee - Secret Dakota Ring.mp3"
    assert mp3_file.stat().st_size > 100_000, (
        f"MP3 file unexpectedly small: {mp3_file.stat().st_size} bytes"
    )

    # 3. Mutagen ID3 Tag Verification
    audio = MP3(str(mp3_file), ID3=ID3)
    assert audio.tags is not None, "MP3 tags missing"

    tags = audio.tags
    assert str(tags.get("TIT2")) == "Effullmee", f"Incorrect TIT2 title tag: {tags.get('TIT2')}"
    assert "Secret Dakota Ring" in str(tags.get("TPE1")), (
        f"Incorrect TPE1 artist tag: {tags.get('TPE1')}"
    )
    assert str(tags.get("TALB")) == "Do Not Leave Baggage All the Way", (
        f"Incorrect TALB album tag: {tags.get('TALB')}"
    )
    assert str(tags.get("TDRC")) == "2004", f"Incorrect TDRC year tag: {tags.get('TDRC')}"

    # Verify APIC album art frame
    apic_frames = [v for k, v in tags.items() if k.startswith("APIC")]
    assert len(apic_frames) > 0, "Cover art APIC frame is missing"
    assert len(apic_frames[0].data) > 1000, "Cover art data is empty or corrupted"
