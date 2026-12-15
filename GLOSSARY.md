# Spotidex

A web utility that lets users look up Spotify music, select tracks individually or from collections, and obtain tagged audio files or archives.

## Language

**Track**:
A single Spotify musical recording together with its canonical metadata (title, artists, album, release year, duration, and cover artwork).
_Avoid_: Song, item

**Collection**:
An ordered group of Tracks on Spotify, specifically either a Playlist or an Album.

**Source Match**:
The external audio source (YouTube video) identified as corresponding to a given Track.

**Download Job**:
A server-side unit of work created to acquire, tag, and package either a single Track or a user-selected subset of a Collection.
_Avoid_: Download, batch

**Track Task**:
The per-Track acquisition and metadata-tagging unit tracked within a Download Job.

**Artifact**:
The finished, ready-to-save MP3 or ZIP file produced by a completed Download Job until it expires.
_Avoid_: Archive, output file
