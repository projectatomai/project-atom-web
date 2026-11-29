# Project ATOM video templates

Editable extract of the JSON-driven Ask Anybody / Your apps renderer, including title and app-grid cards, end-card orbit animation, illustrative disclosures, captions, picture and sound assembly. The starter generates synthetic test cards and tone, not clips from the original film. To adapt it, copy template/edit-plan.json and use your own footage, narration, type and music.

Run from this directory with Python 3, Pillow 10+, FFmpeg with libx264, and Arial, Helvetica Neue or DejaVu installed:

```sh
sh make-fixtures.sh
python3 template/render.py --check
python3 template/render.py
```

The sample MP4 and captions are written under template/build. This is the verified subset, not every historical project. The live raw edits, third-party assets, voices, music, prompts, private pipeline and unverified source art are not included. The code follows the repository MIT license; see ARTWORK.md for the original logo artwork.
