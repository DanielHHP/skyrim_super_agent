import json
from pathlib import Path

import pytest

from app.runtime.adapters import CodexOutputParser
from app.runtime.models import ProtocolError
from app.runtime.protocol import ByteLineFramer

FIXTURES = Path(__file__).parent / "fixtures"


def test_byte_framer_reassembles_json_and_split_chinese_character():
    payload = (
        json.dumps(
            {
                "type": "mock",
                "event": "output",
                "content": "会员",
            },
            ensure_ascii=False,
        ).encode()
        + b"\n"
    )
    split_at = payload.index("会".encode()) + 1
    framer = ByteLineFramer(max_line_bytes=1024)

    assert framer.feed(payload[:split_at]) == []
    lines = framer.feed(payload[split_at:])

    assert len(lines) == 1
    assert json.loads(lines[0])["content"] == "会员"


def test_byte_framer_enforces_protocol_record_limit():
    framer = ByteLineFramer(max_line_bytes=4)

    with pytest.raises(ProtocolError, match="protocol_record_too_large"):
        framer.feed(b"12345")


def test_codex_fixture_maps_thread_text_result_unknown_and_usage():
    parser = CodexOutputParser(max_line_bytes=2 * 1024 * 1024)
    raw = (FIXTURES / "codex_exec_json.jsonl").read_bytes()
    parsed = []

    # Deliberately split through multibyte characters as stream reads can do.
    for start in range(0, len(raw), 37):
        parsed.extend(parser.feed(raw[start : start + 37]))
    parsed.extend(parser.finish())

    assert [item.output for item in parsed if item.output] == [
        "会员提醒规则分析完成。"
    ]
    result = next(item for item in parsed if item.result_text is not None)
    assert result.result_text == "会员提醒规则分析完成。"
    assert result.is_error is False
    assert parser.session_id == "01a1f45e-5b40-7250-a4f1-0376d248f39c"
    assert parser.result_seen is True
    assert parser.result_is_error is False
    assert parser.usage is not None
    assert parser.usage.input_tokens == 364
    assert parser.usage.cache_read_tokens == 20224
    assert parser.usage.cache_write_tokens == 0
    assert parser.usage.output_tokens == 69
    assert parser.usage.reasoning_tokens == 62
    assert parser.usage.cost_usd is None
    assert parser.usage.is_cumulative is False
    assert parser.usage.source == "codex_turn_completed"
    assert "future.bookkeeping_event" in parser.unknown_event_types
    assert "turn.started" not in parser.unknown_event_types


def test_codex_failed_turn_and_top_level_error():
    parser = CodexOutputParser(max_line_bytes=1024)
    parsed = parser.feed(
        b'{"type":"turn.failed","error":{"message":"quota"}}\n'
    )

    assert parsed[0].is_error is True
    assert parsed[0].error_message == "quota"
    assert parser.usage is None

    transient = CodexOutputParser(1024)
    error = transient.feed(
        b'{"type":"error","message":"login required"}\n'
    )
    assert error[0].error_message == "login required"
    assert error[0].terminal_error is False
    assert transient.result_is_error is False
    assert CodexOutputParser(1024).feed(
        b'{"type":"error","message":"Reconnecting... 2/5 (request timed out)"}\n'
    )[0].terminal_error is False


def test_codex_invalid_json_and_duplicate_result_are_protocol_errors():
    with pytest.raises(ProtocolError, match="invalid_json"):
        CodexOutputParser(1024).feed(b"not-json\n")

    parser = CodexOutputParser(1024)
    parser.feed(b'{"type":"turn.completed","usage":{}}\n')
    with pytest.raises(ProtocolError, match="duplicate_turn_completed"):
        parser.feed(b'{"type":"turn.completed","usage":{}}\n')


def test_resumed_codex_usage_is_marked_cumulative():
    parser = CodexOutputParser(1024, resumed=True)
    parsed = parser.feed(
        b'{"type":"turn.completed","usage":'
        b'{"input_tokens":100,"cached_input_tokens":40,'
        b'"output_tokens":5,"reasoning_output_tokens":0}}\n'
    )

    assert parsed[0].usage is not None
    assert parsed[0].usage.input_tokens == 60
    assert parsed[0].usage.is_cumulative is True


def test_codex_rejects_non_uuid_thread_id():
    with pytest.raises(ProtocolError, match="codex_invalid_thread_id"):
        CodexOutputParser(1024).feed(
            b'{"type":"thread.started","thread_id":"--not-a-uuid"}\n'
        )
