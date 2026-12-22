# DragShift macOS end-to-end — 20/20 passed

| # | Scenario | Result | Detail | Time |
|---|---|---|---|---|
| 1 | JPG → PNG | ✅ | D-Photo.png · 2400×1600 | 10.5s |
| 2 | JPG → WEBP | ✅ | D-Photo.webp · 2400×1600 | 9.1s |
| 3 | JPG → HEIC | ✅ | D-Photo.heic · 2400×1600 | 10.1s |
| 4 | JPG → PDF | ✅ | D-Photo.pdf · 1 page(s) | 8.9s |
| 5 | PNG → JPG | ✅ | D-Graphic.jpg · 800×533 | 8.9s |
| 6 | PDF → JPG (3 pages) | ✅ | 3 × .jpg | 9.1s |
| 7 | PDF → TXT | ✅ | D-Report.txt | 9.1s |
| 8 | DOCX → PDF | ✅ | D-Letter.pdf · 1 page(s) | 9.6s |
| 9 | PDF Split 1, 2-3 (window) | ✅ | 2 PDFs | 13.4s |
| 10 | PDF Rotate | ✅ | all pages at 90° | 10.1s |
| 11 | PDF Compress | ✅ | 227 KB → 108 KB | 10.4s |
| 12 | Merge 2 PDFs | ✅ | 5 pages | 13.6s |
| 13 | Compress (window, Enter) | ✅ | 354 KB → 112 KB | 12.3s |
| 14 | Resize 50% (window, Enter) | ✅ | 2400×1600 → 1200×800 | 12.3s |
| 15 | Add BG (window, Enter) | ✅ | 800×533 → 992×725 | 12.8s |
| 16 | Metadata: remove all (Enter) | ✅ | 0 metadata fields left | 12.2s |
| 17 | MP4 → MOV | ✅ | D-ClipA.mov · 2.0s | 8.6s |
| 18 | MP3 → WAV | ✅ | D-Song.wav · 3.0s | 8.8s |
| 19 | Join 2 videos (window, Enter) | ✅ | D-ClipA Joined.mp4 · 4.0s | 16.5s |
| 20 | Slices filled before the mouse moves | ✅ | files read from the drag pasteboard | 0s |