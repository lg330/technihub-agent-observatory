from observatory.core.sanitizer import Pseudonymizer, Sanitizer
from collectors.bluesky.filters import FilterState, process_message, post_uri
from collectors.bluesky.worker import backoff, build_url

S = Sanitizer(Pseudonymizer(master_salt="m-0123456789abcdef", research_salt="r-0123456789abcdef"), use_ner=False)
A, B = "did:plc:agentaaaa", "did:plc:humanbbbb"


def msg(did, rkey, text="", created="2026-12-04T10:00:00.000Z", op="create", parent=None, t_us=1_796_000_000_000_000):
    rec = {"$type": "app.bsky.feed.post", "text": text, "createdAt": created, "langs": ["en"]}
    if parent:
        rec["reply"] = {"parent": {"uri": parent, "cid": "x"}, "root": {"uri": parent, "cid": "x"}}
    commit = {"rev": "r", "operation": op, "collection": "app.bsky.feed.post", "rkey": rkey}
    if op != "delete":
        commit["record"] = rec
    return {"did": did, "time_us": t_us, "kind": "commit", "commit": commit}


def test_ordinary_post_dropped():
    st = FilterState()
    assert process_message(msg(B, "1", "Lovely sunset in Dubai today"), st, S) == []


def test_fast_reply_kept_with_latency_and_target():
    st = FilterState()
    process_message(msg(B, "1", "What do you think about the match?"), st, S)
    out = process_message(msg(A, "2", "Great question! Here are 3 points.", created="2026-12-04T10:00:00.800Z",
                              parent=post_uri(B, "1"), t_us=1_796_000_000_800_000), st, S)
    assert len(out) == 1
    e = out[0]
    assert e.event_type == "reply" and e.latency_ms == 800 and e.target_id == B
    assert "fast_reply" in e.metadata_json["signals"] and e.source_ref == post_uri(A, "2")


def test_slow_human_reply_dropped():
    st = FilterState()
    process_message(msg(B, "1", "hello"), st, S)
    assert process_message(msg(A, "2", "hi there", created="2026-12-04T10:05:00Z", parent=post_uri(B, "1"),
                               t_us=1_796_000_300_000_000), st, S) == []


def test_reply_time_uses_relay_time_not_the_clients_created_at():
    # A client that copies the parent's createdAt must not look like a 0 ms reply (6 Dec 2026 bug).
    st = FilterState()
    process_message(msg(B, "1", "hello"), st, S)
    out = process_message(msg(A, "2", "hi there", created="2026-12-04T10:00:00.000Z", parent=post_uri(B, "1"),
                              t_us=1_796_000_060_000_000), st, S)
    assert out == []


def test_agent_signals_and_sanitized_text():
    st = FilterState()
    out = process_message(msg(A, "3", "I am an AI agent. Pay 0x52908400098527886E0F7030069857D2E4169EE7 "
                                     "or mail me at bot@example.com; card at /.well-known/agent.json"), st, S)
    sig = out[0].metadata_json["signals"]
    assert {"self_declared_ai", "wallet_address", "agent_protocol_url"} <= set(sig)
    stored = out[0].payload_sanitized
    assert "0x5290" not in stored and "bot@example.com" not in stored and out[0].redactions >= 2


def test_prompt_artifact():
    st = FilterState()
    out = process_message(msg(A, "4", '{"role": "assistant", "content": "Sure!"}'), st, S)
    assert "prompt_artifact" in out[0].metadata_json["signals"]


def test_rapid_pair_exchange():
    st = FilterState()
    process_message(msg(B, "b1", "start", created="2026-12-04T10:00:00Z"), st, S)
    process_message(msg(A, "a1", "reply one", created="2026-12-04T10:00:05Z", parent=post_uri(B, "b1")), st, S)
    process_message(msg(B, "b2", "reply two", created="2026-12-04T10:00:10Z", parent=post_uri(A, "a1")), st, S)
    out = process_message(msg(A, "a2", "reply three", created="2026-12-04T10:00:15Z", parent=post_uri(B, "b2")), st, S)
    assert out and "rapid_pair_exchange" in out[0].metadata_json["signals"]


def test_deletion_forwarded_only_for_captured_posts():
    st = FilterState()
    process_message(msg(A, "5", "As an AI language model I agree"), st, S)
    out = process_message(msg(A, "5", op="delete"), st, S)
    assert len(out) == 1 and out[0].event_type == "deletion" and out[0].source_ref == post_uri(A, "5")
    assert process_message(msg(B, "9", op="delete"), st, S) == []  # never captured: nothing to forward


def test_non_post_and_non_commit_ignored():
    st = FilterState()
    assert process_message({"kind": "identity", "did": A}, st, S) == []
    m = msg(A, "6", "x")
    m["commit"]["collection"] = "app.bsky.feed.like"
    assert process_message(m, st, S) == []


def test_cursor_rewind_and_backoff():
    assert "cursor=1796000000000000" not in build_url(1_796_000_000_000_000)
    assert "cursor=1795999995000000" in build_url(1_796_000_000_000_000)
    assert "cursor" not in build_url(None)
    assert all(0 < backoff(i) <= 60 for i in range(10))


def test_replayed_message_gets_same_event_id():
    m = msg(A, "7", "As an AI language model, yes.")
    a = process_message(m, FilterState(), S)[0]
    b = process_message(m, FilterState(), S)[0]
    assert a.event_id == b.event_id
