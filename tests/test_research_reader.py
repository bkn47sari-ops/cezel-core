import pytest

from app.research_reader import extract_html_text


def test_extracts_title_and_visible_text_only():
    result = extract_html_text(
        "<html><head><title>Research report</title>"
        "<script>steal secrets()</script></head><body>"
        "<h1>Findings</h1><p>Solar output rose 12%.</p>"
        "<style>.hidden{display:none}</style></body></html>"
    )
    assert result["title"] == "Research report"
    assert "Findings" in result["text"]
    assert "Solar output rose 12%." in result["text"]
    assert "steal secrets" not in result["text"]
    assert ".hidden" not in result["text"]
    assert result["raw_html_stored"] is False


def test_extracted_text_is_bounded_and_reports_truncation():
    result = extract_html_text("<p>" + ("x" * 25_000) + "</p>")
    assert len(result["text"]) == 20_000
    assert result["truncated"] is True


def test_rejects_oversized_html_payload():
    with pytest.raises(ValueError, match="html_payload_too_large"):
        extract_html_text("<p>" + ("x" * 1_000_001) + "</p>")
