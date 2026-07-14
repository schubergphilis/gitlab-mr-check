#
# Copyright 2026 gitlab-mr-check
#
# Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""gitlab-mr-check."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

from gitlab_mr_check import (
    MRApprovalResult,
    ProjectMRAuditResult,
    evaluate_mr_4eyes,
    evaluate_mrs_4eyes_per_project,
    get_mrs_by_projects,
    mr_is_indirect_merge,
    mr_is_merged,
    mr_updated_in_years,
)

if TYPE_CHECKING:
    import gitlab.v4.objects

__author__ = 'gitlab-mr-check <yhoorneman@schubergphilis.com>'
__docformat__ = 'google'
__date__ = '23-04-2026'
__copyright__ = 'Copyright 2026, gitlab-mr-check'
__credits__ = ['gitlab-mr-check']
__license__ = 'Apache-2.0'
__maintainer__ = 'gitlab-mr-check'
__email__ = '<yhoorneman@schubergphilis.com>'
__status__ = 'Development'


def test_sanity() -> None:
    """Sanity check."""
    assert True


def test_mr_is_merged() -> None:
    """mr_is_merged returns True only when state is merged."""
    mr_merged = cast('gitlab.v4.objects.ProjectMergeRequest', SimpleNamespace(state='merged'))
    mr_open = cast('gitlab.v4.objects.ProjectMergeRequest', SimpleNamespace(state='opened'))
    assert mr_is_merged(mr_merged) is True
    assert mr_is_merged(mr_open) is False


def test_mr_updated_in_years() -> None:
    """mr_updated_in_years matches the update year against the allowed list."""
    mr = cast('gitlab.v4.objects.ProjectMergeRequest', SimpleNamespace(updated_at='2024-06-15T10:00:00.000Z'))
    assert mr_updated_in_years(mr, [2024]) is True
    assert mr_updated_in_years(mr, [2023, 2025]) is False


def _merge_mr(
    *,
    draft: bool = False,
    squash: bool = False,
    sha: str = 'head',
    merge_commit_sha: str | None = 'mergecommit',
) -> gitlab.v4.objects.ProjectMergeRequest:
    """Build a minimal merged-MR stand-in for indirect-merge detection."""
    return cast(
        'gitlab.v4.objects.ProjectMergeRequest',
        SimpleNamespace(
            draft=draft,
            work_in_progress=False,
            squash=squash,
            squash_commit_sha=None,
            sha=sha,
            merge_commit_sha=merge_commit_sha,
        ),
    )


def _project_with_parents(parent_ids: list[str]) -> gitlab.v4.objects.Project:
    """Fake project whose merge commit reports the given parent ids."""
    commit = SimpleNamespace(parent_ids=parent_ids)
    return cast('gitlab.v4.objects.Project', SimpleNamespace(commits=SimpleNamespace(get=lambda _sha: commit)))


def _raising_project() -> gitlab.v4.objects.Project:
    """Fake project that fails the test if its merge commit is ever fetched."""

    def _fail(_sha: str) -> object:
        msg = 'commits.get should not be called for this MR'
        raise AssertionError(msg)

    return cast('gitlab.v4.objects.Project', SimpleNamespace(commits=SimpleNamespace(get=_fail)))


def test_mr_is_indirect_merge_true_for_merged_draft() -> None:
    """A merged MR that is still a draft cannot have been merged through GitLab."""
    mr = _merge_mr(draft=True)
    assert mr_is_indirect_merge(mr, _raising_project(), 'merge') is True


def test_mr_is_indirect_merge_true_when_head_not_parent() -> None:
    """Merge-commit merge whose parents exclude the MR head is indirect (the !49 shape)."""
    mr = _merge_mr(sha='head', merge_commit_sha='mc')
    project = _project_with_parents(['target-tip', 'some-other-branch-head'])
    assert mr_is_indirect_merge(mr, project, 'merge') is True


def test_mr_is_indirect_merge_false_when_head_is_parent() -> None:
    """A genuine merge commit has the MR head as one of its parents."""
    mr = _merge_mr(sha='head', merge_commit_sha='mc')
    project = _project_with_parents(['target-tip', 'head'])
    assert mr_is_indirect_merge(mr, project, 'merge') is False


def test_mr_is_indirect_merge_false_for_fast_forward() -> None:
    """Fast-forward: merge_commit_sha equals the head, so no commit lookup is needed."""
    mr = _merge_mr(sha='head', merge_commit_sha='head')
    assert mr_is_indirect_merge(mr, _raising_project(), 'merge') is False


def test_mr_is_indirect_merge_false_for_squash_and_non_merge_methods() -> None:
    """Squash and non-merge methods rewrite commits; parentage cannot be checked."""
    squashed = _merge_mr(squash=True, sha='head', merge_commit_sha='mc')
    assert mr_is_indirect_merge(squashed, _raising_project(), 'merge') is False
    rebased = _merge_mr(sha='head', merge_commit_sha='mc')
    assert mr_is_indirect_merge(rebased, _raising_project(), 'rebase_merge') is False


def test_project_result_excludes_indirect_from_counts() -> None:
    """Indirect merges are informational: excluded from pass/fail counts and percentage."""
    result = ProjectMRAuditResult(
        name='group/repo',
        mr_results=[
            MRApprovalResult(iid=1, passed=True, reasoning=''),
            MRApprovalResult(iid=2, passed=False, reasoning=''),
            MRApprovalResult(iid=3, passed=True, reasoning='', indirect_merge=True),
        ],
    )
    assert [mr.iid for mr in result.mrs_passed] == [1]
    assert [mr.iid for mr in result.mrs_failed] == [2]
    assert [mr.iid for mr in result.mrs_indirect] == [3]
    assert result.passed is False
    assert result.percentage == 50.0  # 1 passed of 2 non-indirect MRs
    assert 'Indirect: 1' in result.summary


def _fake_mr(
    *,
    approvers: list[str],
    author: str = 'alice',
    target_branch: str = 'main',
    draft: bool = False,
) -> gitlab.v4.objects.ProjectMergeRequest:
    """Build a minimal MR stand-in for the 4-eyes evaluation path."""
    approved_by = [{'user': {'username': name}} for name in approvers]
    return cast(
        'gitlab.v4.objects.ProjectMergeRequest',
        SimpleNamespace(
            iid=1,
            title='t',
            web_url='u',
            state='merged',
            created_at='2024-01-01T00:00:00Z',
            updated_at='2024-01-01T00:00:00Z',
            author={'username': author},
            target_branch=target_branch,
            approvals=SimpleNamespace(get=lambda: SimpleNamespace(approved_by=approved_by)),
            # A genuine direct merge: head is the parent of its own merge commit.
            draft=draft,
            work_in_progress=draft,
            squash=False,
            squash_commit_sha=None,
            sha='head',
            merge_commit_sha='mergecommit',
        ),
    )


def test_evaluate_mr_4eyes_keeps_passing_mr_regardless_of_branch() -> None:
    """A passing MR is kept even when it targets a non-default branch."""
    mr = _fake_mr(approvers=['bob'], target_branch='feature')
    result = evaluate_mr_4eyes(mr, default_branch='main')
    assert result is not None
    assert result.passed is True


def test_evaluate_mr_4eyes_drops_failing_mr_to_non_default_branch() -> None:
    """A failing MR targeting a non-default branch is excluded from the audit."""
    mr = _fake_mr(approvers=[], target_branch='feature')
    assert evaluate_mr_4eyes(mr, default_branch='main') is None


def test_evaluate_mr_4eyes_keeps_failing_mr_to_default_branch() -> None:
    """A failing MR targeting the default branch is a real 4-eyes finding, so it is kept."""
    mr = _fake_mr(approvers=[], target_branch='main')
    result = evaluate_mr_4eyes(mr, default_branch='main')
    assert result is not None
    assert result.passed is False


def test_evaluate_mr_4eyes_marks_indirect_merge_passed_with_note() -> None:
    """An unapproved indirect merge is marked passed and flagged with an explanatory note."""
    mr = _fake_mr(approvers=[], target_branch='main', draft=True)
    result = evaluate_mr_4eyes(mr, default_branch='main')
    assert result is not None
    assert result.indirect_merge is True
    assert result.passed is True
    assert 'merged indirectly' in result.reasoning


def test_evaluate_mr_4eyes_without_default_branch_skips_filtering() -> None:
    """When no default branch is supplied, no branch-based exclusion is applied."""
    mr = _fake_mr(approvers=[], target_branch='feature')
    result = evaluate_mr_4eyes(mr)
    assert result is not None
    assert result.passed is False


def test_evaluate_mrs_per_project_filters_dropped_mrs() -> None:
    """evaluate_mrs_4eyes_per_project omits MRs that evaluate_mr_4eyes drops."""
    project_mrs = {
        'group/repo': [
            _fake_mr(approvers=['bob'], target_branch='main'),  # kept: passes
            _fake_mr(approvers=[], target_branch='feature'),  # dropped: fails, non-default branch
            _fake_mr(approvers=[], target_branch='main'),  # kept: fails on the trunk
        ],
    }
    results = evaluate_mrs_4eyes_per_project(project_mrs, {'group/repo': 'main'})
    assert len(results) == 1
    assert [mr.passed for mr in results[0].mr_results] == [True, False]


def test_get_mrs_by_projects_uses_supplied_name_for_lazy_projects() -> None:
    """get_mrs_by_projects keys the result by the supplied name and never reads project.name.

    Lazy projects (gl.projects.get(id, lazy=True)) only know their id; reading any other
    attribute raises AttributeError. The function must therefore take (name, project)
    pairs and use the name argument as the dict key.
    """

    class _RaisingOnAttrs:
        """Stand-in for a lazy gitlab Project: attribute access (other than mergerequests) raises."""

        def __init__(self, mrs: list[Any]) -> None:
            self.mergerequests = SimpleNamespace(list=lambda **_: mrs)

        def __getattr__(self, item: str) -> None:
            msg = f'lazy Project has no attribute {item!r}'
            raise AttributeError(msg)

    mr_a = SimpleNamespace(state='merged')
    projects = [
        ('group/repo-one', _RaisingOnAttrs([mr_a])),
        ('group/repo-two', _RaisingOnAttrs([])),
    ]

    result = get_mrs_by_projects(projects, state='merged', iterator=True)

    assert set(result) == {'group/repo-one', 'group/repo-two'}
    assert result['group/repo-one'] == [mr_a]
    assert result['group/repo-two'] == []
