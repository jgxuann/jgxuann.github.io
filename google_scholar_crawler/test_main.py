import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from google_scholar_crawler import main as crawler


def api_response(articles, total=65, status="Success"):
    return {
        "search_metadata": {"status": status},
        "articles": articles,
        "cited_by": {"table": [{"citations": {"all": total, "since_2021": 60}}]},
    }


ARTICLES = [
    {"title": "First & Best Paper", "cited_by": {"value": 56}},
    {"title": "Uncited Paper"},
]


class ResponseParserTests(unittest.TestCase):
    def test_parses_total_and_publication_citations(self):
        total, papers = crawler.parse_response(api_response(ARTICLES), require_total=True)
        self.assertEqual(total, 65)
        self.assertEqual(papers, {"First & Best Paper": 56, "Uncited Paper": 0})

    def test_rejects_api_error(self):
        with self.assertRaisesRegex(RuntimeError, "quota exceeded"):
            crawler.parse_response({"error": "quota exceeded"}, require_total=True)

    def test_rejects_invalid_total(self):
        response = api_response(ARTICLES)
        response["cited_by"]["table"] = []
        with self.assertRaisesRegex(RuntimeError, "total citation"):
            crawler.parse_response(response, require_total=True)


class FetchTests(unittest.TestCase):
    def test_uses_one_request_when_all_articles_fit(self):
        session = Mock()
        response = Mock(ok=True)
        response.json.return_value = api_response(ARTICLES)
        session.get.return_value = response

        total, papers = crawler.fetch_profile("author", "secret", session=session)

        self.assertEqual((total, len(papers)), (65, 2))
        self.assertEqual(session.get.call_count, 1)
        params = session.get.call_args.kwargs["params"]
        self.assertEqual(params["num"], 100)
        self.assertEqual(params["start"], 0)

    def test_fetches_subsequent_page(self):
        first_articles = [
            {"title": f"Paper {index}", "cited_by": {"value": index}}
            for index in range(crawler.PAGE_SIZE)
        ]
        second_articles = [{"title": "New Paper", "cited_by": {"value": 1}}]
        session = Mock()
        first = Mock(ok=True)
        first.json.return_value = api_response(first_articles)
        second = Mock(ok=True)
        second.json.return_value = api_response(second_articles)
        session.get.side_effect = [first, second]

        total, papers = crawler.fetch_profile("author", "secret", session=session)

        self.assertEqual(total, 65)
        self.assertEqual(len(papers), crawler.PAGE_SIZE + 1)
        self.assertEqual(session.get.call_args_list[1].kwargs["params"]["start"], 100)


class SaveTests(unittest.TestCase):
    def test_success_writes_compatible_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "citations.json"
            with patch.dict("os.environ", {"SERPAPI_API_KEY": "secret"}), patch.object(
                crawler, "OUTPUT", output
            ), patch.object(crawler, "fetch_profile", return_value=(65, {"Paper": 3})):
                self.assertTrue(crawler.main())

            saved = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(
                set(saved), {"source", "profile_id", "updated_at", "total_citations", "papers"}
            )
            self.assertEqual(saved["papers"], {"Paper": 3})

    def test_api_failure_keeps_existing_export(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "citations.json"
            existing = '{"total_citations": 65}\n'
            output.write_text(existing, encoding="utf-8")
            with patch.dict("os.environ", {"SERPAPI_API_KEY": "secret"}), patch.object(
                crawler, "OUTPUT", output
            ), patch.object(crawler, "fetch_profile", side_effect=RuntimeError("quota exceeded")):
                self.assertFalse(crawler.main())
            self.assertEqual(output.read_text(encoding="utf-8"), existing)

    def test_missing_api_key_keeps_existing_export(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "citations.json"
            existing = '{"total_citations": 65}\n'
            output.write_text(existing, encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True), patch.object(crawler, "OUTPUT", output):
                self.assertFalse(crawler.main())
            self.assertEqual(output.read_text(encoding="utf-8"), existing)

    def test_api_key_is_redacted_from_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "citations.json"
            with patch.dict("os.environ", {"SERPAPI_API_KEY": "top-secret"}), patch.object(
                crawler, "OUTPUT", output
            ), patch.object(
                crawler, "fetch_profile", side_effect=RuntimeError("rejected top-secret")
            ), self.assertLogs(level="ERROR") as logs:
                self.assertFalse(crawler.main())
            self.assertNotIn("top-secret", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
