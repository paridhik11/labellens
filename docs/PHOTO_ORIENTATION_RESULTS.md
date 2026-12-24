# EXIF orientation correction

The previous PIL readers ignored EXIF orientation, a camera metadata field describing how pixels should be
displayed. A photo displayed upright in the browser could therefore reach OCR rotated or mirrored. The
shared `src/cv/image_io.py` normalizes all eight EXIF orientations before OCR and public barcode reading.
OCR means optical character recognition, turning image pixels into text. Source upload bytes remain unchanged.
Coordinates refer to the displayed image orientation. Existing OpenCV quality checks already honor orientation.

The test protocol in `reports/exif_protocol.json` was frozen before measurement. Development seeds 713/714
and separate validation seeds 931/932 each generate two marked synthetic labels from one template family.
Each has clean, simulated scan and simulated photo conditions, with orientations 1, 2 and 6. These are
correlated variants of two labels per split, not 18 independent real-world labels. The unchanged RapidOCR
engine reads both old and corrected pixel inputs. No threshold, model, vocabulary or extraction rule was tuned.

The metric is expected field-line recall: how many of six expected text lines appear after only case and
whitespace normalization. It does not penalize extra false lines and is not complete field-extraction accuracy.
Prefix or spacing differences beyond that normalization count as misses. Actual OCR lines are retained in JSON.

| Validation condition | Images | Expected lines | Before | Corrected |
|---|---:|---:|---:|---:|
| Clean | 6 | 36 | 4/36 (11.1%) | 12/36 (33.3%) |
| Simulated scan | 6 | 36 | 2/36 (5.6%) | 6/36 (16.7%) |
| Simulated photo | 6 | 36 | 10/36 (27.8%) | 30/36 (83.3%) |

Development produced the same per-condition counts. The validation run was performed once after development,
with no intervening policy changes. Protocol SHA-256:
`ce84521f69d5e0e80eab71d1dfdd6e94555fe4075def888105b4d00adf647434`.

Exact measurement commands:

```sh
OMP_NUM_THREADS=1 .venv312/bin/python scripts/cv_experiments/exif_eval.py --split development --out reports/exif_development.json
OMP_NUM_THREADS=1 .venv312/bin/python scripts/cv_experiments/exif_eval.py --split validation --out reports/exif_validation.json
```

Actual output:

```text
development clean: 6 images, expected lines 36, baseline 4, candidate 12
development scan: 6 images, expected lines 36, baseline 2, candidate 6
development photo: 6 images, expected lines 36, baseline 10, candidate 30
validation clean: 6 images, expected lines 36, baseline 4, candidate 12
validation scan: 6 images, expected lines 36, baseline 2, candidate 6
validation photo: 6 images, expected lines 36, baseline 10, candidate 30
```

The script refuses to overwrite an existing report; use a new output filename for reproduction. Ground truth
is used only for scoring, not supplied to OCR. Test identifiers are the existing explicitly synthetic zero
placeholder, not invented usable GTINs. Unit tests verify all eight orientations against exact expected pixels
and verify that ordinary images are unchanged. Synthetic benchmark plumbing tests are distinct from these
measured OCR results.

This supports a narrow claim: fixing ignored orientation improved line recall on this frozen synthetic test.
It does not establish general phone-photo, physical-print or medicine-name recognition accuracy. The earlier
real-photo gap recorded in the project audit has not been remeasured. A separate consented, human-labeled real
photo set, split by product and capture session, is still needed before making those claims.
