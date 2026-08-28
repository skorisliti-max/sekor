from tui_gateway.subagent_progress import build_subagent_progress_payload


def test_completion_projection_preserves_logical_schema_failure_evidence():
    schema_errors = ["'city' is a required property"]

    payload = build_subagent_progress_payload(
        "subagent.complete",
        None,
        None,
        {
            "goal": "produce the address",
            "task_index": 2,
            "task_count": 3,
            "subagent_id": "child-2",
            "status": "completed",
            "outcome": "failed",
            "summary": "{}",
            "schema_valid": False,
            "schema_errors": schema_errors,
            "schema_retries": 1,
            "error": "Final answer does not satisfy the declared output_schema.",
            "error_authoritative": True,
            "exit_reason": "completed",
            "interrupted": False,
            "tool_error_count": 0,
        },
    )

    assert payload["status"] == "completed"
    assert payload["outcome"] == "failed"
    assert payload["schema_valid"] is False
    assert payload["schema_errors"] == schema_errors
    assert payload["schema_retries"] == 1
    assert payload["error_authoritative"] is True
    assert "output_schema" in str(payload["error"])
    assert payload["exit_reason"] == "completed"
    assert payload["interrupted"] is False


def test_projection_keeps_existing_tool_preview_and_rollup_contract():
    payload = build_subagent_progress_payload(
        "subagent.tool",
        "terminal",
        "pytest -q",
        {
            "goal": "test",
            "task_index": 0,
            "task_count": 1,
            "api_calls": "4",
            "files_read": ["a.py"],
            "files_written": ["b.py"],
            "toolsets": ["terminal"],
        },
    )

    assert payload == {
        "api_calls": 4,
        "files_read": ["a.py"],
        "files_written": ["b.py"],
        "goal": "test",
        "task_count": 1,
        "task_index": 0,
        "text": "pytest -q",
        "tool_name": "terminal",
        "tool_preview": "pytest -q",
        "toolsets": ["terminal"],
    }
