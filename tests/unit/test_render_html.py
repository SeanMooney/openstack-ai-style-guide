# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License. You may obtain
# a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#      Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
# License for the specific language governing permissions and limitations
# under the License.

"""Test cases for HTML rendering script."""

import io
import json
import pathlib
import sys
from unittest import mock

import fixtures
from testtools import matchers

from tests import test


class TestRenderHtml(test.NoDBTestCase):
    """Test cases for render_html_from_json.py."""

    def setUp(self):
        super().setUp()
        self.render_html = test.load_script(
            'skills/teim-review/scripts/render_html_from_json.py'
        )

    def _create_sample_review(self):
        """Create sample review data.

        :returns: Dictionary with sample review data
        """
        return {
            'context': {
                'change': 'Change 12345',
                'scope': 'Modified roles/ai_code_review',
                'impact': 'Adds structured output support',
            },
            'statistics': {
                'critical': 1,
                'high': 2,
                'warnings': 3,
                'suggestions': 1,
                'total': 7,
            },
            'statistics_html_only': {
                'critical': 0,
                'high': 0,
                'warnings': 0,
                'suggestions': 0,
                'total': 0,
            },
            'issues': {
                'critical': [
                    {
                        'title': 'Authentication check is missing',
                        'description': 'Security vulnerability',
                        'confidence': 0.95,
                        'reporting_mode': 'inline',
                        'location': 'roles/ai_code_review/tasks/main.yaml:25',
                        'impact': 'Allows unauthorized access',
                        'remediation_priority': 'Immediate',
                        'recommendation': 'Add authentication check',
                    }
                ],
                'high': [],
                'warnings': [],
                'suggestions': [],
            },
            'positive_observations': [
                {'category': 'Recognition', 'observation': 'Good structure'}
            ],
            'patch_level_observations': [],
            'out_of_patch_observations': [],
            'summary': {
                'assessment': 'Needs work',
                'priority_focus': 'Address the security finding before merge',
                'detailed_summary': (
                    'The review identified multiple security issues that '
                    'must be addressed before this change can merge.'
                ),
            },
        }

    def test_render_html_with_valid_data(self):
        """Test HTML generation with valid review data."""
        review_data = self._create_sample_review()
        html_content = self.render_html.render_html_template(review_data)
        issue_summary = html_content.split('<summary', 1)[1].split(
            '</summary>', 1
        )[0]

        # Verify HTML structure using matchers (H203/H204 compliance)
        self.assertThat(html_content, matchers.Contains('<!DOCTYPE html>'))
        self.assertThat(html_content, matchers.Contains('<title>Code Review Report</title>'))
        self.assertThat(html_content, matchers.Contains('1 Critical'))
        self.assertThat(
            issue_summary,
            matchers.Contains('Authentication check is missing'),
        )
        self.assertThat(
            issue_summary,
            matchers.Not(matchers.Contains('Security vulnerability')),
        )
        self.assertThat(html_content, matchers.Contains('Security vulnerability'))

    def test_render_html_preserves_complete_finding_text(self):
        """HTML output includes content beyond the former length limits."""
        review_data = self._create_sample_review()
        issue = review_data['issues']['critical'][0]
        issue['description'] = ('d' * 600) + ' DESCRIPTION-END'
        issue['recommendation'] = ('r' * 1100) + ' RECOMMENDATION-END'

        html_content = self.render_html.render_html_template(review_data)

        self.assertThat(html_content, matchers.Contains('DESCRIPTION-END'))
        self.assertThat(html_content, matchers.Contains('RECOMMENDATION-END'))

    def test_render_html_uses_stored_confidence_precision(self):
        """HTML displays the JSON number without independently rounding it."""
        review_data = self._create_sample_review()
        review_data['issues']['critical'][0]['confidence'] = 0.125

        html_content = self.render_html.render_html_template(review_data)

        self.assertThat(html_content, matchers.Contains('Confidence: 0.125'))

    def test_empty_report_does_not_render_stale_minor_fix_assessment(self):
        """Legacy empty reports cannot display stale merge caveats."""
        review = self._create_sample_review()
        for stats in ('statistics', 'statistics_html_only'):
            review[stats] = dict.fromkeys(review[stats], 0)
        review['issues'] = dict.fromkeys(review['issues'], [])
        review['summary']['assessment'] = 'Ready with minor fixes'
        review['summary']['priority_focus'] = 'Address remaining review notes'

        html = self.render_html.render_html_template(review)

        self.assertIn('No retained findings', html)
        self.assertNotIn('Ready with minor fixes', html)
        self.assertNotIn('Address remaining review notes', html)

    def test_incomplete_assessment_is_preserved(self):
        """An incomplete review must not display a clean assessment."""
        normalizer = test.load_script(
            'skills/teim-review/scripts/normalize_review_report.py'
        )
        report, _diagnostics = normalizer.normalize_report({})

        html = self.render_html.render_html_template(report)

        self.assertIn('Overall Assessment</strong>: Incomplete', html)
        self.assertIn('Review completion and coverage were not established', html)
        self.assertNotIn('No retained findings', html)

    def test_summary_counts_html_only_findings(self):
        """Zero inline findings must not hide HTML-only review concerns."""
        review = self._create_sample_review()
        review['statistics'] = dict.fromkeys(review['statistics'], 0)
        review['statistics_html_only']['high'] = 1
        review['statistics_html_only']['total'] = 1
        review['issues']['high'] = review['issues'].pop('critical')
        review['issues']['critical'] = []
        review['summary']['assessment'] = 'Ready'

        html = self.render_html.render_html_template(review)
        summary = html.split('aria-label="Summary"', 1)[1]

        self.assertIn('0 Critical, 1 High', summary)
        self.assertIn('0 inline, 1 HTML-only', summary)
        self.assertIn('Overall Assessment</strong>: Needs work', summary)

    def test_coverage_text_is_escaped(self):
        """Free-text coverage must not introduce markup into the report."""
        review = self._create_sample_review()
        review['summary']['detailed_summary'] = 'Read <script>policy</script>'
        html = self.render_html.render_html_template(review)
        self.assertIn('Read &lt;script&gt;policy&lt;/script&gt;', html)
        self.assertNotIn('<script>policy</script>', html)

    def test_extract_review_data_from_wrapper(self):
        """Test extracting review data from Claude CLI wrapper."""
        wrapper_data = {
            'type': 'result',
            'structured_output': self._create_sample_review(),
        }

        extracted = self.render_html.extract_review_data(wrapper_data)
        self.assertIn('context', extracted)
        self.assertIn('issues', extracted)

    def test_load_json_with_trailing_text(self):
        """Test loading JSON with trailing text (Claude CLI output)."""
        tempdir = pathlib.Path(self.useFixture(fixtures.TempDir()).path)
        json_file = tempdir / 'review.json'
        review_data = self._create_sample_review()

        # Write JSON with trailing text (Claude CLI behavior)
        with json_file.open('w') as f:
            f.write(json.dumps(review_data))
            f.write('\nAdditional text from Claude CLI\n')

        loaded = self.render_html.load_json_with_trailing_text(json_file)
        self.assertThat(loaded['statistics']['total'], matchers.Equals(7))

    def test_escape_html_special_characters(self):
        """Test HTML escaping prevents XSS."""
        self.assertThat(
            self.render_html.escape_html('<script>alert("xss")</script>'),
            matchers.Equals(
                '&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;'
            ),
        )

    def test_render_statistics_section(self):
        """Test statistics HTML generation."""
        stats = {'critical': 2, 'high': 3, 'warnings': 5, 'suggestions': 1, 'total': 11}
        stats_html_only = {'critical': 0, 'high': 1, 'warnings': 2, 'suggestions': 0, 'total': 3}

        html = self.render_html.render_statistics_section(stats, stats_html_only)
        self.assertThat(html, matchers.Contains('2'))  # Critical count
        self.assertThat(html, matchers.Contains('stat-critical'))
        self.assertThat(html, matchers.Contains('stat-high'))
        self.assertThat(html, matchers.Contains('HTML report only'))  # html_only row shown

    def test_render_statistics_section_no_html_only(self):
        """Test statistics section without html_only findings."""
        stats = {'critical': 1, 'high': 0, 'warnings': 0, 'suggestions': 0, 'total': 1}
        stats_html_only = {'critical': 0, 'high': 0, 'warnings': 0, 'suggestions': 0, 'total': 0}

        html = self.render_html.render_statistics_section(stats, stats_html_only)
        self.assertThat(html, matchers.Contains('stat-critical'))
        # html_only row should not appear when all counts are zero
        self.assertThat(
            html, matchers.Not(matchers.Contains('HTML report only'))
        )

    def test_render_out_of_patch_observations_empty(self):
        """Empty list returns empty string."""
        html = self.render_html.render_out_of_patch_observations([])
        self.assertThat(html, matchers.Equals(''))

    def test_render_out_of_patch_observations_normal(self):
        """Observations are rendered with location, description, and suggestion."""
        observations = [
            {
                'location': 'nova/compute/manager.py:42',
                'description': 'Potential resource leak in cleanup path',
                'suggestion': 'Address in a follow-up patch',
            }
        ]
        html = self.render_html.render_out_of_patch_observations(observations)
        self.assertThat(html, matchers.Contains('nova/compute/manager.py:42'))
        self.assertThat(html, matchers.Contains('Potential resource leak'))
        self.assertThat(html, matchers.Contains('follow-up patch'))
        self.assertThat(html, matchers.Contains('Out-of-Patch Observations'))

    def test_render_out_of_patch_observations_html_escaping(self):
        """Special characters in observation fields are escaped."""
        observations = [
            {
                'location': 'path/to/file.py:1',
                'description': '<script>alert("xss")</script>',
                'suggestion': 'Use & instead of &&',
            }
        ]
        html = self.render_html.render_out_of_patch_observations(observations)
        self.assertThat(html, matchers.Not(matchers.Contains('<script>')))
        self.assertThat(html, matchers.Contains('&lt;script&gt;'))
        self.assertThat(html, matchers.Contains('&amp;'))

    def test_render_html_template_includes_out_of_patch(self):
        """render_html_template includes out-of-patch section when data present."""
        review_data = self._create_sample_review()
        review_data['out_of_patch_observations'] = [
            {
                'location': 'nova/compute/manager.py:42',
                'description': 'Potential resource leak in cleanup path',
                'suggestion': 'Address in a follow-up patch',
            }
        ]
        html_content = self.render_html.render_html_template(review_data)
        self.assertThat(html_content, matchers.Contains('Out-of-Patch Observations'))
        self.assertThat(html_content, matchers.Contains('nova/compute/manager.py:42'))
        self.assertThat(html_content, matchers.Contains('Potential resource leak'))

    def test_render_patch_level_observations_normal(self):
        """Patch-level observations render with impact and recommendation."""
        observations = [
            {
                'description': 'The change alters behavior without a clear anchor',
                'impact': 'Operators may see different scheduling decisions',
                'recommendation': 'Add a focused release note before merge',
            }
        ]
        html = self.render_html.render_patch_level_observations(observations)
        self.assertThat(html, matchers.Contains('Patch-Level Observations'))
        self.assertThat(html, matchers.Contains('different scheduling decisions'))
        self.assertThat(html, matchers.Contains('release note before merge'))

    def test_main_rejects_failed_execution_envelope(self):
        """A failed model result cannot render as a successful review."""
        tempdir = pathlib.Path(self.useFixture(fixtures.TempDir()).path)
        json_file = tempdir / 'invalid-review.json'
        html_file = tempdir / 'invalid-review.html'
        review_data = self._create_sample_review()
        json_file.write_text(json.dumps({
            'is_error': True, 'structured_output': review_data,
        }))

        stderr = io.StringIO()
        with (
            mock.patch.object(
                sys,
                'argv',
                [
                    'render_html_from_json.py',
                    str(json_file),
                    str(html_file),
                ],
            ),
            mock.patch.object(sys, 'stderr', stderr),
        ):
            error = self.assertRaises(SystemExit, self.render_html.main)

        self.assertThat(error.code, matchers.Equals(1))
        self.assertThat(
            stderr.getvalue(),
            matchers.Contains('Expected a successful review object'),
        )
        self.assertThat(html_file.exists(), matchers.Equals(False))

    def test_main_rejects_non_object_json(self):
        """CLI rendering should fail cleanly on non-object JSON."""
        tempdir = pathlib.Path(self.useFixture(fixtures.TempDir()).path)
        for payload_name, payload in (
            ('invalid-review-list.json', '[]'),
            ('invalid-review-null.json', 'null'),
        ):
            json_file = tempdir / payload_name
            html_file = tempdir / f'{payload_name}.html'
            json_file.write_text(payload)

            with mock.patch.object(
                sys,
                'argv',
                [
                    'render_html_from_json.py',
                    str(json_file),
                    str(html_file),
                ],
            ):
                error = self.assertRaises(SystemExit, self.render_html.main)

            self.assertThat(error.code, matchers.Equals(1))
            self.assertThat(html_file.exists(), matchers.Equals(False))
