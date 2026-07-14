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

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

import gitlab
import gitlab.v4.objects

from gitlab_mr_check.helpers.config import Config

__author__ = 'gitlab-mr-check <yhoorneman@schubergphilis.com>'
__docformat__ = 'google'
__date__ = '23-04-2026'
__copyright__ = 'Copyright 2026, gitlab-mr-check'
__credits__ = ['gitlab-mr-check']
__license__ = 'Apache-2.0'
__maintainer__ = 'gitlab-mr-check'
__email__ = '<yhoorneman@schubergphilis.com>'
__status__ = 'Development'

LOGGER_BASENAME = 'gitlab-mr-check'
LOGGER = logging.getLogger(LOGGER_BASENAME)
LOGGER.addHandler(logging.NullHandler())

# System-note text GitLab attaches when an MR's commits reached the target branch
# by another route (sibling branch/MR, direct push, or a git merge outside the UI).
# Verify this against the target instance; the merge-field short-circuit is the fallback.
INDIRECT_MERGE_NOTE = 'merged manually'


@dataclass
class MRApprovalResult:
    """Result of a 4-eyes approval check for a single merge request."""

    iid: int
    passed: bool
    reasoning: str
    title: str = ''
    web_url: str = ''
    state: str = ''
    created_at: str = ''
    updated_at: str = ''
    indirect_merge: bool = False


@dataclass
class ProjectMRAuditResult:
    """Aggregated audit result for all merge requests in a project."""

    name: str
    mr_results: list[MRApprovalResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Return True if all non-indirect MRs in this project passed the 4-eyes check."""
        return all(mr.passed for mr in self.mr_results if not mr.indirect_merge)

    @property
    def mrs_passed(self) -> list[MRApprovalResult]:
        """Return the list of MRs that passed (excluding indirect merges)."""
        return [mr for mr in self.mr_results if mr.passed and not mr.indirect_merge]

    @property
    def mrs_failed(self) -> list[MRApprovalResult]:
        """Return the list of MRs that failed (excluding indirect merges)."""
        return [mr for mr in self.mr_results if not mr.passed and not mr.indirect_merge]

    @property
    def mrs_indirect(self) -> list[MRApprovalResult]:
        """Return the list of MRs that were merged indirectly (informational, not pass/fail)."""
        return [mr for mr in self.mr_results if mr.indirect_merge]

    @property
    def percentage(self) -> float:
        """Return the pass percentage across all non-indirect MRs."""
        total = len(self.mrs_passed) + len(self.mrs_failed)
        return (len(self.mrs_passed) / total * 100) if total else 0

    @property
    def summary(self) -> str:
        """Return a human-readable summary line."""
        return (
            f'Passed: {len(self.mrs_passed)}, Failed: {len(self.mrs_failed)}, '
            f'Indirect: {len(self.mrs_indirect)}, Percentage: {self.percentage:.2f}%'
        )

    def to_dict(self) -> dict:
        """Serialise this result including all computed properties."""
        result = asdict(self)
        for attr in dir(self):
            if not attr.startswith('_') and attr not in result:
                value = getattr(self, attr)
                if not callable(value):
                    result[attr] = value
        return result


def get_groups_recursive(gl: gitlab.Gitlab, group_id_or_name: str | int) -> list[Any]:
    """Recursively collect a group and all of its subgroups."""
    group = gl.groups.get(group_id_or_name)
    result = [group]
    for subgroup in group.subgroups.list(all=True):
        result.extend(get_groups_recursive(gl, subgroup.id))
    return result


def has_4eyes_approval(mr: gitlab.v4.objects.ProjectMergeRequest) -> MRApprovalResult:
    """Check whether a merge request satisfies the 4-eyes approval requirement."""
    approvals = mr.approvals.get()
    approved_by = approvals.approved_by
    author = mr.author['username']
    approvers = {user['user']['username'] for user in approved_by}
    passed = bool(approvers - {author})
    reasoning = f'MR !{mr.iid} by {author} approved by {", ".join(approvers)} - 4-eyes approval: {passed}'
    return MRApprovalResult(
        iid=mr.iid,
        passed=passed,
        reasoning=reasoning,
        title=mr.title,
        web_url=mr.web_url,
        state=mr.state,
        created_at=mr.created_at,
        updated_at=mr.updated_at,
    )


def mr_is_merged(mr: gitlab.v4.objects.ProjectMergeRequest) -> bool:
    """Return True if the MR state is merged."""
    return mr.state == 'merged'


def mr_is_indirect_merge(mr: gitlab.v4.objects.ProjectMergeRequest) -> bool:
    """Return True if the MR was merged indirectly rather than through GitLab.

    An indirect merge is one where the MR's commits reached the target branch by
    another route (a sibling branch/MR with the same commits, a direct push, or a
    git merge outside the UI). GitLab flips such an MR to ``merged`` without
    recording a merge user or merge commit, and attaches a "merged manually"
    system note. The MR therefore has no approvals of its own, so its 4-eyes
    result is meaningless and should be reported as informational.

    To keep API calls low we short-circuit on fields already present: if GitLab
    recorded a merge user or merge/squash commit, it was a real merge and we skip
    the extra notes call.
    """
    if any(getattr(mr, name, None) for name in ('merge_user', 'merge_commit_sha', 'squash_commit_sha')):
        return False
    return any(
        getattr(note, 'system', False) and INDIRECT_MERGE_NOTE in (getattr(note, 'body', '') or '').lower()
        for note in mr.notes.list(all=True)
    )


def mr_updated_in_years(mr: gitlab.v4.objects.ProjectMergeRequest, years: list[int]) -> bool:
    """Return True if the MR was last updated in one of the given calendar years."""
    return datetime.fromisoformat(mr.updated_at).year in years


def get_mrs_by_project(project: gitlab.v4.objects.Project, **list_kwargs: Any) -> list[Any]:  # noqa: ANN401
    """Return all MRs from a project matching the given server-side list filters."""
    return list(project.mergerequests.list(**list_kwargs))


def get_mrs_by_projects(projects: list[tuple[str, Any]], **list_kwargs: Any) -> dict[str, list[Any]]:  # noqa: ANN401
    """Return a mapping of project name to MR list using the given server-side list filters."""
    return {name: get_mrs_by_project(project, **list_kwargs) for name, project in projects}


def evaluate_mr_4eyes(
    mr: gitlab.v4.objects.ProjectMergeRequest,
    default_branch: str | None = None,
) -> MRApprovalResult | None:
    """Evaluate a single MR's 4-eyes approval.

    Returns ``None`` when the MR should be excluded from the audit: a failed MR
    that did not target the project's ``default_branch`` (the trunk) is not a
    4-eyes concern and is dropped. Failed MRs that were merged indirectly are
    kept but flagged as informational (see ``mr_is_indirect_merge``).
    """
    result = has_4eyes_approval(mr)
    if result.passed:
        return result
    if default_branch is not None and mr.target_branch != default_branch:
        return None
    if mr_is_indirect_merge(mr):
        result.indirect_merge = True
        result.reasoning = (
            f'MR !{mr.iid} merged indirectly (commits reached the target branch '
            f'via another branch/MR); its own approvals do not apply'
        )
    return result


def evaluate_mrs_4eyes_per_project(
    project_mrs: dict[str, list[Any]],
    default_branches: dict[str, str | None] | None = None,
) -> list[ProjectMRAuditResult]:
    """Evaluate 4-eyes approval for every MR in every project.

    ``default_branches`` maps a project name to its default branch; failed MRs
    that did not target it are excluded. When omitted, no branch filtering is
    applied.
    """
    default_branches = default_branches or {}
    results = []
    for name, mrs in project_mrs.items():
        default_branch = default_branches.get(name)
        mr_results = [result for mr in mrs if (result := evaluate_mr_4eyes(mr, default_branch)) is not None]
        results.append(ProjectMRAuditResult(name=name, mr_results=mr_results))
    return results


def filter_empty_results_by_field(items: list[Any], field_name: str) -> list[Any]:
    """Return only items where the given field is truthy."""
    return [r for r in items if getattr(r, field_name)]


def sort_results_by_field(items: list[Any], field_name: str) -> list[Any]:
    """Return items sorted ascending by the given field."""
    return sorted(items, key=lambda r: getattr(r, field_name))


def audit(url: str, token: str, config: Config) -> list[ProjectMRAuditResult]:
    """Run the full GitLab MR 4-eyes audit and return the results.

    Args:
        url: GitLab instance URL.
        token: GitLab personal access token.
        config: Parsed configuration object.

    Returns:
        List of per-project audit results, sorted by pass status, with empty projects excluded.
    """
    LOGGER.info('Starting audit validation for GitLab Merge Requests 4-eyes approval')
    gl = gitlab.Gitlab(url, token, retry_transient_errors=True, timeout=60)

    LOGGER.info('Getting the groups recursively')
    gl_groups = []
    for group_cfg in config.gitlab.groups:
        gl_groups.extend(get_groups_recursive(gl, group_cfg.name))
    for group in gl_groups:
        LOGGER.info('  Group: %s (path: %s)', group.name, group.full_path)

    LOGGER.info('Getting the projects under the groups')
    gl_projects = []
    default_branches: dict[str, str | None] = {}
    for group in gl_groups:
        group_projects = group.projects.list(all=True, archived=False)
        LOGGER.info('  Group %s: %d project(s)', group.full_path, len(group_projects))
        for project in group_projects:
            LOGGER.info('    Project: %s (default branch: %s)', project.path_with_namespace, project.default_branch)
            default_branches[project.path_with_namespace] = project.default_branch
            gl_projects.append((project.path_with_namespace, gl.projects.get(project.id, lazy=True)))
    LOGGER.info('Found %d project(s)', len(gl_projects))

    LOGGER.info('Getting the merge requests under the projects')
    years = config.gitlab.audit.years
    gl_project_mrs = get_mrs_by_projects(
        projects=gl_projects,
        state='merged',
        updated_after=f'{min(years)}-01-01T00:00:00Z',
        updated_before=f'{max(years) + 1}-01-01T00:00:00Z',
        iterator=True,
        per_page=50,
    )

    LOGGER.info('Evaluating merge requests for 4-eyes approval')
    results = evaluate_mrs_4eyes_per_project(gl_project_mrs, default_branches)
    results = filter_empty_results_by_field(results, 'mr_results')
    return sort_results_by_field(results, 'passed')
