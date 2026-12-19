#!/usr/bin/env python3
"""Test run of the application documents without any API call: CV, resume and cover letter PDFs, zipped.

    python tools/test_application.py [--job job.json] [--answer answer.json] [--out folder]

--job:    {"title", "company", "location", "url", "description"}; a made-up posting if left out.
--answer: what the model would have returned (cvgen.SCHEMA); the untailored profile if left out.
The profile comes from JOBWATCH_DATA (default ./data). The database and the documents folder are not touched.
"""
import argparse
import json
import os
import sys
import zipfile
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobwatch import cvgen                      # noqa: E402
from jobwatch.env import DATA, FONT_DIR, PHOTO_PATH   # noqa: E402
from jobwatch.services import documents         # noqa: E402

SAMPLE_JOB = {"id": "test:1", "title": "Senior Unity Developer", "company": "Example Studio", "location": "Remote (Europe)",
              "url": "https://example.com/jobs/1",
              "description": "Made-up test posting. We need a senior Unity / C# developer for our platform team: "
                             "SDK integrations, shared systems, tooling and performance on a live mobile game."}


class FixedAnswer:
    """Stands in for the language model."""

    def __init__(self, answer):
        self.answer = answer

    def json(self, **_):
        return SimpleNamespace(data=self.answer, model="no API (test run)")


def build(job, answer, out):
    """Writes the documents into out and returns the path of the zip."""
    job = dict(SAMPLE_JOB, **(job or {}))
    profile = documents.load_profile()
    data = cvgen.tailor(FixedAnswer(answer or cvgen.untailored(profile, job)), profile, job, job["description"])
    photo = PHOTO_PATH if cvgen.photo_default(job) and os.path.isfile(PHOTO_PATH) else None
    os.makedirs(out, exist_ok=True)
    paths = {k: os.path.join(out, v) for k, v in documents.doc_names(profile).items()}
    cvgen.render_cv_pdf(paths["cv"], profile, data, FONT_DIR, photo)
    cvgen.render_resume_pdf(paths["resume"], profile, data, FONT_DIR, photo)
    cvgen.render_letter_pdf(paths["letter"], profile, data, FONT_DIR)
    with open(os.path.join(out, "Cover_Letter.txt"), "w", encoding="utf-8") as fh:
        fh.write(data["cover_letter"])
    name, blob = documents.cv_package(job, paths)
    target = os.path.join(out, name)
    with open(target, "wb") as fh:
        fh.write(blob)
    with zipfile.ZipFile(target, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("posting.txt", "%(title)s\n%(company)s · %(location)s\n%(url)s\n\n%(description)s" % job)
        z.writestr("notes.txt", "\n".join([data["email_subject"], ""] + data["match_notes"]))
    return target


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job")
    ap.add_argument("--answer")
    ap.add_argument("--out", default=os.path.join(DATA, "test-output"))
    args = ap.parse_args()

    def read(path):
        if not path:
            return None
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    target = build(read(args.job), read(args.answer), args.out)
    with zipfile.ZipFile(target) as z:
        print(target)
        for info in z.infolist():
            print("  %-50s %d bytes" % (info.filename, info.file_size))


if __name__ == "__main__":
    main()
