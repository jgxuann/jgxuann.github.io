import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from google_scholar_crawler import main as crawler


PROFILE_HTML = """
<html><body>
  <div id="gsc_prf_in">Example Author</div>
  <table id="gsc_rsb_st"><tbody><tr><td>Citations</td><td class="gsc_rsb_std">1,234</td></tr></tbody></table>
  <table>
    <tr class="gsc_a_tr">
      <td><a class="gsc_a_at">First &amp; Best Paper</a></td>
      <td class="gsc_a_c"><a class="gsc_a_ac">56</a></td>
    </tr>
    <tr class="gsc_a_tr">
      <td><a class="gsc_a_at">Uncited Paper</a></td>
      <td class="gsc_a_c"><a class="gsc_a_ac"></a></td>
    </tr>
  </table>
</body></html>
"""


class ProfileParserTests(unittest.TestCase):
    def test_parses_total_and_publication_citations(self):
        total, papers = crawler.parse_profile_page(PROFILE_HTML)
        self.assertEqual(total, 1234)
        self.assertEqual(papers, {"First & Best Paper": 56, "Uncited Paper": 0})

    def test_rejects_non_profile_page(self):
        with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
            crawler.parse_profile_page("<html><body>Our systems detected unusual traffic</body></html>")

    def test_http_block_keeps_existing_export_and_succeeds(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "citations.json"
            existing = '{"total_citations": 65}\n'
            output.write_text(existing, encoding="utf-8")
            with patch.object(crawler, "OUTPUT", output), patch.object(
                crawler, "fetch_profile", side_effect=requests.HTTPError("403 Forbidden")
            ):
                self.assertFalse(crawler.main())
            self.assertEqual(output.read_text(encoding="utf-8"), existing)


if __name__ == "__main__":
    unittest.main()
