"""Regression tests for execute_code output redaction (#95509).

Both execute_code paths (remote and local) used ``code_file=True``, which
skips the ENV-assignment pass — so a script that printed ``.env``-shaped
``KEY=value`` lines passed opaque secret values through verbatim. The
terminal tool already solves this class by switching to ``code_file=False``
for env dumps; ``_redact_exec_output`` applies the same pass to sandbox
stdout/stderr unconditionally. All secret-shaped literals below are
synthetic and non-usable.
"""

from tools.code_execution_tool import _redact_exec_output


def test_env_shaped_dump_is_masked():
    """The reporter's exact failure shape: .env lines leak under code_file=True."""
    out = _redact_exec_output(
        "GITHUB_TOKEN=ghp_MAxxxx\n"
        "GEMINI_API_KEY=AQ.AbC123...\n"
        "GROQ_API_KEY=gsk_W8xyz"
    )
    assert "ghp_MAxxxx" not in out
    assert "AQ.AbC123" not in out
    assert "gsk_W8xyz" not in out
    assert out.count("=") == 3  # keys survive, values masked


def test_opaque_values_without_known_prefix_are_masked():
    """Env-dump values with no recognized token prefix still get masked."""
    out = _redact_exec_output(
        "INTERNAL_SECRET=opaque_random_48char_value_no_known_prefix\n"
        "DB_PASSWORD=hunter2style"
    )
    assert "opaque_random_48char_value_no_known_prefix" not in out
    assert "hunter2style" not in out


def test_programmatic_env_lookups_stay_readable():
    """The #2852 guard: KEY=os.getenv('X') references names, not secrets."""
    out = _redact_exec_output('GITHUB_TOKEN=os.getenv("GITHUB_TOKEN")')
    assert out == 'GITHUB_TOKEN=os.getenv("GITHUB_TOKEN")'


def test_plain_output_without_secret_keywords_is_unchanged():
    """Prose keys and ordinary diagnostics must not be mangled."""
    text = "processed 3 files\nauthor=Smith\ntotal=42\nOK"
    assert _redact_exec_output(text) == text


def test_both_execute_code_paths_use_the_env_pass():
    """The remote and local redaction sites must route through the helper.

    Pins the wiring, not just the helper: grep-level guarantee that neither
    path regresses to a bare ``code_file=True`` call.
    """
    import inspect

    import tools.code_execution_tool as cet

    source = inspect.getsource(cet)
    assert "redact_sensitive_text(stdout_text, code_file=True)" not in source
    assert source.count("_redact_exec_output(") >= 3  # def + remote + local(stdout/stderr)
