#!/usr/bin/env python3
# Copyright 2026 Sean Mooney
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License. You may obtain
# a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
# License for the specific language governing permissions and limitations
# under the License.

"""Build a review report from validated teim-review findings."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from review_summary import finding_assessment


SEVERITIES = ('critical', 'high', 'warnings', 'suggestions')


def load_json(path: Path) -> Any:
    """Load a JSON artifact, unwrapping Claude structured output."""
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, dict) and data.get('is_error'):
        raise ValueError('review execution failed; cannot assemble a clean report')
    if isinstance(data, dict) and isinstance(data.get('structured_output'), dict):
        return data['structured_output']
    return data


def empty_stats() -> dict[str, int]:
    """Return empty report statistics."""
    stats = {severity: 0 for severity in SEVERITIES}
    stats['total'] = 0
    return stats


def issue_from_finding(finding: dict[str, Any]) -> dict[str, Any]:
    """Convert a changed-line finding to a report issue."""
    severity = finding['severity']
    base = {
        'title': finding['title'],
        'description': finding['description'],
        'confidence': round(float(finding['confidence']), 3),
        'location': finding['location'],
    }
    if severity in ('critical', 'high'):
        base.update(
            {
                'impact': finding['impact'],
                'remediation_priority': (
                    'Immediate' if severity == 'critical' else 'Before merge'
                ),
                'recommendation': finding['recommendation'],
            }
        )
    elif severity == 'warnings':
        base.update(
            {
                'impact': finding['impact'],
                'suggestion': finding['recommendation'],
            }
        )
    else:
        base.update(
            {
                'impact': finding['impact'],
                'recommendation': finding['recommendation'],
            }
        )
    return base


def patch_observation(finding: dict[str, Any]) -> dict[str, str]:
    """Convert a patch-level finding to a report observation."""
    return {
        'description': finding['description'],
        'impact': finding['impact'],
        'recommendation': finding['recommendation'],
    }


def is_commit_message_finding(finding: dict[str, Any]) -> bool:
    """Return whether a patch-level finding targets the commit message."""
    location = finding.get('location') or ''
    return (
        finding.get('anchor_kind') == 'patch_level'
        and location.startswith('/COMMIT_MSG:')
    )


def out_of_patch_observation(finding: dict[str, Any]) -> dict[str, str]:
    """Convert an out-of-patch finding to a report observation."""
    return {
        'description': finding['description'],
        'location': finding['location'] or 'unknown:1',
        'suggestion': finding['recommendation'],
    }


def context_from_validated(
    validated: dict[str, Any],
    review_context: dict[str, Any],
) -> dict[str, str]:
    """Build final report context."""
    validated_context = validated.get('context', {})
    change = validated_context.get('change') or review_context.get('change')
    scope = validated_context.get('scope') or review_context.get('scope')
    impact = (
        review_context.get('impact')
        or validated_context.get('impact')
        or 'Review impact was not provided by the prepared context'
    )
    return {
        'change': change or 'No change summary available',
        'scope': scope or 'No review scope available',
        'impact': impact,
    }


def summary_for(
    report: dict[str, Any], accepted_count: int, rejected_count: int = 0,
    review_basis: str = '',
) -> dict[str, str]:
    """Build a deterministic review summary."""
    inline = report['statistics']
    html = report['statistics_html_only']
    assessment = finding_assessment(report)
    if accepted_count == 0:
        assessment = {
            'assessment': 'No findings',
            'priority_focus': 'No concern met the review admission gate',
        }
    if accepted_count + rejected_count == 0:
        outcome = (
            'The reviewer produced no candidates. Validation had no individual '
            'claims to assess; it was not a second full review. '
        )
    else:
        outcome = (
            f'Validation accepted {accepted_count} and rejected '
            f'{rejected_count} candidate(s). '
        )
    coverage = review_basis or 'Coverage and execution evidence were not recorded.'
    qualification = (
        'Absence of findings is not proof of correctness or merge approval. '
        if accepted_count == 0 else ''
    )
    return {
        **assessment,
        'detailed_summary': (
            f'{outcome}{qualification}'
            f'Review coverage and limitations: {coverage}\n\n'
            f'{inline["total"]} finding(s) are eligible for inline publication '
            f'before deterministic routing, and {html["total"]} finding(s) are '
            'represented as patch-level or out-of-patch observations.'
        ),
    }


def build_report(
    validated: dict[str, Any],
    review_context: dict[str, Any],
) -> dict[str, Any]:
    """Build a review report from validated findings."""
    report: dict[str, Any] = {
        'context': context_from_validated(validated, review_context),
        'statistics': empty_stats(),
        'statistics_html_only': empty_stats(),
        'issues': {severity: [] for severity in SEVERITIES},
        'patch_level_observations': [],
        'out_of_patch_observations': [],
        'positive_observations': [],
    }

    accepted = validated.get('accepted_findings', [])
    for finding in accepted:
        severity = finding['severity']
        anchor_kind = finding['anchor_kind']
        if (
            anchor_kind == 'changed_line' and finding.get('location')
        ) or is_commit_message_finding(finding):
            report['issues'][severity].append(issue_from_finding(finding))
            report['statistics'][severity] += 1
        elif anchor_kind == 'out_of_patch':
            report['out_of_patch_observations'].append(
                out_of_patch_observation(finding)
            )
            report['statistics_html_only'][severity] += 1
        else:
            report['patch_level_observations'].append(
                patch_observation(finding)
            )
            report['statistics_html_only'][severity] += 1

    report['statistics']['total'] = sum(
        report['statistics'][severity] for severity in SEVERITIES
    )
    report['statistics_html_only']['total'] = sum(
        report['statistics_html_only'][severity] for severity in SEVERITIES
    )
    report['summary'] = summary_for(
        report, len(accepted), len(validated.get('rejected_findings', [])),
        validated.get('context', {}).get('review_basis', ''),
    )
    return report


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description='Build review-report.raw.json from validated findings'
    )
    parser.add_argument('--validated-findings', required=True, type=Path)
    parser.add_argument('--review-context', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--validated-output', type=Path)
    return parser.parse_args()


def main() -> int:
    """Run the report builder CLI."""
    args = parse_args()
    try:
        validated = load_json(args.validated_findings)
        review_context = load_json(args.review_context)
        if not isinstance(validated, dict) or not all(
            isinstance(validated.get(key), list)
            for key in ('accepted_findings', 'rejected_findings')
        ):
            raise ValueError('completed review requires accepted and rejected finding lists')
        if not isinstance(review_context, dict):
            raise ValueError('review context must be an object')
    except (OSError, ValueError) as exc:
        print(f'ERROR: failed to load input artifact: {exc}', file=sys.stderr)
        return 1

    report = build_report(validated, review_context)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.validated_output is not None:
        args.validated_output.parent.mkdir(parents=True, exist_ok=True)
        args.validated_output.write_text(
            json.dumps(validated, indent=2) + '\n',
            encoding='utf-8',
        )
    print(f'Review report written to {args.output}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
