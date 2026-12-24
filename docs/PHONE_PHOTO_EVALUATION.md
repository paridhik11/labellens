# Genuine phone-photo evaluation

Status for 2026-12-24: no local genuine phone-capture dataset with human-checked reference text was found.
The existing DailyMed demo images are artwork with simulated camera conditions. CV3 contains public package
photographs with undocumented camera types and LLM-generated references. Its frozen downloader currently
rejects `candidate_02.jpg` because returned bytes do not match its historical checksum. That failure is retained
in `reports/clean_validation/photo_acquisition.log`. Neither dataset establishes human-validated phone accuracy.
The old manifest, labels and frozen test split have not been changed.

An online source review also found [MedPackID](https://data.mendeley.com/datasets/d23kndp3sv/1).
Its publisher explicitly states that its medicine images have bounding-box annotations but no OCR text
ground truth. It is not a replacement for human-referenced device-label phone captures and was not mixed
into the professional device benchmark. No accuracy number from that source is claimed for LabelLens.

## Required local data

Use a consented local folder, for example ignored `data/device_phone_eval/`. Capture packaging without
patient information. A person must transcribe visible product name, lot and expiry from each photo and
record unreadable fields as JSON `null`. Do not use catalog titles or barcode contents as printed-text references.
The evaluator checks provenance declarations, not whether a person actually performed the review.

Keep product families and capture sessions entirely in one split. Development is for choosing changes;
validation is opened once after the implementation is frozen. Related product sizes, repeated frames and
the same printed package must stay together. Keep medicine and device datasets separate. The current
evaluator accepts the professional device module only.

Store the following JSON structure beside the images, with real values replacing every placeholder.
Add at least one independently grouped record to each of `development` and `validation`; a useful benchmark
needs substantially more diversity than that minimum. This is a format example, not a populated evaluation set.

```json
{
  "module": "device",
  "reference_provenance": "human",
  "records": [
    {
      "file": "development_001.jpg",
      "sha256": "REPLACE_WITH_FILE_SHA256",
      "split": "development",
      "family": "REPLACE_WITH_PRODUCT_FAMILY",
      "capture_session": "REPLACE_WITH_CAPTURE_SESSION",
      "capture_kind": "phone",
      "condition": "photo",
      "reviewer": "REPLACE_WITH_REVIEWER_ID",
      "consent": true,
      "fields": {"product_name": null, "lot": null, "expiry": null}
    }
  ]
}
```

The example deliberately has no invented names, identifiers, reference values or image checksums. It cannot
run as-is. Accepted conditions are `clean`, `scan` and `photo`, reported separately. State what each condition
means for the acquisition protocol; do not reclassify difficult captures after seeing results. Image checksums
can be computed with `shasum -a 256 path/to/image.jpg` on macOS or `sha256sum` on Linux.

## Run and freeze

Use the clean verified environment and run from the repository root:

```sh
OMP_NUM_THREADS=1 .venv312/bin/python -m scripts.cv_experiments.phone_eval --manifest data/device_phone_eval/manifest.json --split development --out data/device_phone_eval/development_baseline.json
```

The extractor receives only image paths. Human text is used only for scoring afterward. The harness runs
the actual API extractor, one image at a time, with a 180-second process limit. Failed extractions count
as misses for every readable reference field; unreadable fields are counted separately and not scored.
Unit tests use artificial fixture bytes and stub predictions to verify bookkeeping; they are not accuracy results.

After choosing a change on development data, freeze the policy:

```sh
.venv312/bin/python -m scripts.cv_experiments.phone_eval --freeze-policy data/device_phone_eval/policy.json
OMP_NUM_THREADS=1 .venv312/bin/python -m scripts.cv_experiments.phone_eval --manifest data/device_phone_eval/manifest.json --split validation --policy data/device_phone_eval/policy.json --out data/device_phone_eval/validation.json
```

Validation refuses a mismatched code/runtime policy. The fingerprint covers extraction code, bundled ONNX
models, relevant package versions, native Tesseract version and local symbol reference bytes. Keep the same
machine and environment for the comparison. The policy does not prove the acquisition or annotations were
honest, or detect every near-duplicate; human acquisition review remains necessary.

Reports preserve individual observed fields, warnings and image hashes. Existing output filenames are never
overwritten. An interrupted report remains marked `running` with its journal preserved; do not present it as
complete. For retry, retain the failed record and use a new output filename. A frozen validation result must
not become a new tuning set. Record any later comparison on fresh, separately collected families.

## What may be claimed

Report exact product-name, lot and expiry counts separately by condition, with all failures included.
State capture devices, sampling, human review, excluded unreadable fields and repeated-package grouping.
Character accuracy, barcode accuracy, medicine matching and symbol detection require their own declared
metrics; this evaluator does not measure them. High software test coverage does not establish phone accuracy.
No new real-phone accuracy number or OCR improvement is claimed in this task without the required data.
