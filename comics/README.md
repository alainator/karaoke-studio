# What the Studio draws its comic pictures with

`prints.py` chooses frames of a song's video and has them drawn here, in the comic style of the singer's country (`comicpage.py`).
Nothing in this folder is loaded from the internet, and nothing of it is an artist's own drawing: the styles are inks, papers, dots
and lines, described from books and articles about each country's comics.

| File | What it is | From, licence |
|---|---|---|
| `comic-gl.js`, `comic-cpu.js` | the drawing engine: how a picture becomes line, ink and paper. `comic-cpu.js` draws on the processor and takes its plan and tables from `comic-gl.js` (the same engine for a graphics chip) | our own comics lab, version 4; the Studio's licence (MIT) |
| `styles.json` | the 106 styles, and which one a song gets (country, language, year). American songs, and songs whose country nobody knows, get `american`: nothing drawn, the film's own picture under small dots, as on Encore's comic screensaver. Engine and numbers belong together: take both or none | the same |
| `draw.js` | runs the engine for `prints.py`, one picture after another | the Studio |
| `faces.onnx` | YuNet, a small model that finds faces (`face_detection_yunet_2023mar.onnx`, 232 KB) | OpenCV Zoo, github.com/opencv/opencv_zoo, MIT: `faces-LICENSE.txt` |
| `fonts/DelaGothicOne-Regular.ttf` | the letters of Japanese and Chinese titles; a song gets the few it needs, as a small file | Dela Gothic One, github.com/syakuzen/DelaGothic, SIL Open Font License 1.1: `fonts/OFL-DelaGothicOne.txt` |

New engine or styles from the lab: copy `comic-gl.js`, `comic-cpu.js` and `styles.json` here (without its
`library` block: that names the singers of one library). Every song is then printed again the next
time it's published, or all at once with `deploy/print-songs.py`; a change of the rules in `prints.py` counts `ENGINE` there up.
