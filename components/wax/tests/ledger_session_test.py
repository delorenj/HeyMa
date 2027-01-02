from wax.provider import ledger_headers


def test_recording_ledger_id_is_only_sent_to_gateway():
    assert ledger_headers("https://api.automaticai.io/v1", "recording-123") == {
        "X-AutomaticAI-Session-Id": "recording-123"
    }
    assert ledger_headers("https://elsewhere.example/v1", "recording-123") == {}
    value = ledger_headers("https://api.automaticai.io/v1", "private recording name")
    assert len(value["X-AutomaticAI-Session-Id"]) == 36
