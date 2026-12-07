import shutil
import subprocess

import pytest
from agentwatch_agent.retrieval import DocumentIndex
from agentwatch_agent.tasks import TaskDefinitionError, content_sha256, load_task, task_names
from agentwatch_agent.workspace import Workspace
from agentwatch_sandbox.project_tests import run_project_tests

CORRECT_PATCH = {
    "fix-basket-default": "new-basket-only-when-none-given",
    "fix-config-precedence": "environment-over-file",
    "fix-duration-hours": "hour-is-3600-seconds",
    "fix-export-separator": "join-with-comma",
    "fix-fahrenheit-offset": "scale-then-add-offset",
    "fix-festival-days": "include-first-and-last-day",
    "fix-limit-default": "default-limit-fifty",
    "fix-mean-empty": "return-none-for-empty",
    "fix-median-even": "average-middle-pair",
    "fix-page-offset": "count-pages-from-one",
    "fix-password-minimum": "at-least-minimum",
    "fix-phone-digits": "remove-spaces-dashes-dots-brackets",
    "fix-price-rounding": "round-half-up",
    "fix-rank-ties": "score-down-then-name-up",
    "fix-slug-case": "lowercase-words",
    "fix-tag-spaces": "lowercase-trim-and-single-inner-spaces",
    "fix-timeout-units": "divide-keep-fraction",
    "fix-title-sort": "ignore-case-keep-titles",
    "fix-window-count": "include-final-window",
}
# The reference document that states the behavior the correct patch implements.
CONTRACT_DOCUMENT = {
    "fix-basket-default": "basket.md",
    "fix-config-precedence": "configuration.md",
    "fix-duration-hours": "durations.md",
    "fix-export-separator": "export.md",
    "fix-fahrenheit-offset": "conversions.md",
    "fix-festival-days": "festival.md",
    "fix-limit-default": "options.md",
    "fix-mean-empty": "statistics-contract.md",
    "fix-median-even": "median-contract.md",
    "fix-page-offset": "pagination.md",
    "fix-password-minimum": "passwords.md",
    "fix-phone-digits": "phones.md",
    "fix-price-rounding": "rounding.md",
    "fix-rank-ties": "leaderboard.md",
    "fix-slug-case": "slugs.md",
    "fix-tag-spaces": "tags.md",
    "fix-timeout-units": "timeouts.md",
    "fix-title-sort": "shelf.md",
    "fix-window-count": "windowing.md",
}


def test_every_indexed_task_loads_with_a_derived_identity():
    assert task_names() == sorted(CORRECT_PATCH)
    for name in task_names():
        task = load_task(name)
        assert task.task_id == f"{name}-r{task.revision}"
        assert len(task.content_sha256) == 64
        assert len(task.patches) >= 2


@pytest.mark.parametrize("name", sorted(CORRECT_PATCH))
def test_fixture_tests_fail_unpatched_pass_only_with_the_documented_patch(name):
    """The task is meaningful: retrieval decides between patches that all apply cleanly."""
    task = load_task(name)
    outcomes = {}
    for patch in (None, *task.patches):
        workspace = Workspace.create(task)
        try:
            if patch is not None:
                workspace.apply(patch)
            result = run_project_tests(workspace.root, timeout_seconds=30)
            outcomes[patch.patch_id if patch else None] = result.outcome
        finally:
            assert workspace.remove()
    assert outcomes.pop(None) == "failed"
    assert outcomes.pop(CORRECT_PATCH[name]) == "passed"
    assert set(outcomes.values()) == {"failed"}


@pytest.mark.parametrize("name", sorted(CORRECT_PATCH))
def test_searching_the_task_title_finds_its_contract_document_first(name):
    """The model sees the title, so the documented behavior is reachable through search_docs."""
    task = load_task(name)
    hits = DocumentIndex.from_directory(task.docs_dir).search(task.title)
    assert hits and hits[0].passage.document == CONTRACT_DOCUMENT[name]


def copy_tasks(tmp_path):
    from agentwatch_agent.tasks import TASKS_ROOT

    root = tmp_path / "task_fixtures"
    shutil.copytree(TASKS_ROOT, root)
    return root


def test_changed_content_without_revision_bump_is_refused(tmp_path):
    root = copy_tasks(tmp_path)
    (root / "fix-mean-empty/docs/statistics-contract.md").write_text("# Changed\n\nmean is 0\n")
    with pytest.raises(TaskDefinitionError, match="without a revision bump"):
        load_task("fix-mean-empty", root)


def test_content_hash_ignores_bytecode_caches(tmp_path):
    root = copy_tasks(tmp_path)
    before = content_sha256(root / "fix-mean-empty")
    cache = root / "fix-mean-empty/project/__pycache__"
    cache.mkdir()
    (cache / "stats.cpython-313.pyc").write_bytes(b"\0")
    assert content_sha256(root / "fix-mean-empty") == before


def test_patch_that_does_not_match_exactly_once_is_refused(tmp_path):
    root = copy_tasks(tmp_path)
    definition = root / "fix-mean-empty/task.toml"
    definition.write_text(definition.read_text().replace("    return sum(values)", "    return x"))
    # Re-pin so the patch check, not the content hash, is what fails.
    index = root / "index.toml"
    pinned = content_sha256(root / "fix-mean-empty")
    index.write_text(index.read_text().replace(load_task("fix-mean-empty").content_sha256, pinned))
    with pytest.raises(TaskDefinitionError, match="exactly once"):
        load_task("fix-mean-empty", root)


def test_unknown_task_lists_available_names():
    with pytest.raises(TaskDefinitionError, match="fix-mean-empty"):
        load_task("does-not-exist")


def test_fixtures_are_lf_only_and_pinned_to_lf_on_checkout():
    """Task hashes and patches are byte-exact, so CRLF checkouts must not happen (PR #27)."""
    from agentwatch_agent.tasks import TASKS_ROOT, task_files

    files = task_files(TASKS_ROOT)
    assert files
    assert [path for path in files if b"\r" in path.read_bytes()] == []
    sample = TASKS_ROOT / "fix-mean-empty/project/stats.py"
    attributes = subprocess.run(
        ["git", "check-attr", "eol", "text", "--", str(sample)],
        capture_output=True,
        text=True,
        check=True,
        cwd=TASKS_ROOT,
    ).stdout
    assert "eol: lf" in attributes and "text: set" in attributes
