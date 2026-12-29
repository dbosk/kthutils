"""Check the text of the release PDF with the same scanner as the cassettes."""

import subprocess
import sys

from vcr_support import scan_text


# The title page and the examples in the woven source contain these literal
# addresses.  Keep these exceptions local to the manual, never the cassettes.
MANUAL_ADDRESSES = {
    "dbosk@kth.se",  # author
    "username@kth.se", "username@ug.kth.se",  # UG
    "jdoe@kth.se", "jdoe@ug.kth.se",  # OneDrive
    "student@kth.se", "grader@kth.se", "test@kth.se",  # forms
    "first@kth.se", "second@kth.se", "anna@kth.se", "bob@kth.se",
    "a@kth.se", "tian@kth.se", "elvan@kth.se", "tolvan@kth.se",  # bookings
}


if __name__ == "__main__":
    # Check extraction itself: an empty pipe must not count as a clean PDF.
    text = subprocess.check_output(
        ["pdftotext", "-enc", "UTF-8", sys.argv[1], "-"], encoding="utf-8"
    )
    if not text.strip():
        sys.exit("Cannot check the manual: pdftotext returned no text.")
    found = False
    for line, kind, _ in scan_text(text, allow=MANUAL_ADDRESSES):
        print(f"Manual text line {line}: possible {kind}", file=sys.stderr)
        found = True
    sys.exit(int(found))
