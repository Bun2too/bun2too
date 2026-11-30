import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock
from urllib.error import HTTPError

from scripts import inspect_schedules


class ScheduleInspectionTests(unittest.TestCase):
    def env(self):
        return {'N8N_BASE_URL': 'https://n8n.example', 'N8N_API_KEY': 'private-n8n',
                'DEPLOY_ENVIRONMENT': 'production', 'RAILWAY_API_TOKEN': 'private-railway',
                'RAILWAY_PROJECT_ID': 'project', 'RAILWAY_ENVIRONMENT_ID': 'environment',
                'N8N_SERVICE_ID': 'service'}

    def transport(self, active=True):
        workflows = [
            {'id': 'daily', 'name': '[production] Marketing daily operations', 'active': active,
             'versionId': 'version-1', 'updatedAt': '2026-11-09T00:00:00Z'},
            {'id': 'health', 'name': 'Marketing service health (production)', 'active': True},
            {'id': 'errors', 'name': 'Bun2too marketing errors (production)', 'active': False},
            {'id': 'other', 'name': 'private-unrelated-workflow', 'active': False},
        ]

        def call(url, headers, method='GET', payload=None):
            if '/workflows?' in url:
                return {'data': workflows}
            if '/workflows/' in url:
                result = dict(next(w for w in workflows if url.endswith('/' + w['id'])))
                result['settings'] = {'timezone': 'America/Chicago', 'errorWorkflow': 'errors'}
                result['nodes'] = [{'type': 'n8n-nodes-base.scheduleTrigger',
                                    'parameters': {'rule': {'interval': [{'expression': '5 8 * * *'}]}}}]
                result['credentials'] = 'private-credential-response'
                return result
            if '/executions?' in url:
                return {'data': [{'id': 'execution-1', 'status': 'success',
                                 'startedAt': '2026-11-26T14:05:00Z', 'private': 'private-draft'}]}
            query = payload['query']
            self.assertNotIn('mutation', query)
            if 'deploymentLogs' in query:
                return {'data': {'deploymentLogs': [
                    {'timestamp': '2026-11-27T01:00:00Z', 'severity': 'error',
                     'message': 'Workflow daily deactivated because trigger failed: private-provider-secret'},
                    {'timestamp': '2026-11-27T01:02:00Z', 'severity': 'error',
                     'message': 'Issue on initial workflow activation try'},
                    {'timestamp': '2026-11-27T01:03:00Z', 'severity': 'warn',
                     'message': 'Workflow activation blocked by policy'},
                    {'timestamp': '2026-11-27T01:01:00Z', 'message': 'private-unrelated-log'},
                ]}}
            self.assertEqual(payload['variables']['input']['environmentId'], 'environment')
            return {'data': {'deployments': {'edges': [{'node': {
                'id': 'deployment-1', 'status': 'SUCCESS', 'createdAt': '2026-11-09T00:00:00Z'}}]}}}

        return Mock(side_effect=call)

    def inspect(self, request, **env):
        return inspect_schedules.inspect(dict(self.env(), **env), request,
            datetime(2026, 11, 30, tzinfo=timezone.utc))

    def test_inspection_is_read_only_scoped_and_omits_private_bodies(self):
        request = self.transport()
        report = self.inspect(request)
        self.assertEqual(len(report['workflows']), 2)
        daily = next(w for w in report['workflows'] if w['id'] == 'daily')
        self.assertEqual(daily['diagnosis'], 'active_without_recent_execution')
        self.assertEqual(daily['versionId'], 'version-1')
        self.assertTrue(any('workflow_deactivated' in row['signals']
                            for row in report['railway']['deployments'][0]['log_signals']))
        signal_sets = [row['signals'] for row in report['railway']['deployments'][0]['log_signals']]
        self.assertIn(['activation_error'], signal_sets)
        self.assertIn(['activation_blocked_by_policy'], signal_sets)
        log_call = next(call for call in request.call_args_list
                        if len(call.args) > 3 and 'deploymentLogs' in call.args[3]['query'])
        self.assertEqual(log_call.args[3]['variables']['startDate'], '2026-11-25T06:00:00+00:00')
        self.assertEqual(log_call.args[3]['variables']['endDate'], '2026-11-30T00:00:00+00:00')
        text = json.dumps(report)
        self.assertNotIn('private-', text)
        for call in request.call_args_list:
            if call.args[0].startswith('https://n8n.example'):
                self.assertTrue(len(call.args) < 3 or call.args[2] == 'GET')
            self.assertNotIn('crew', call.args[0])

    def test_inactive_workflow_is_distinguished_from_missing_triggers(self):
        report = self.inspect(self.transport(active=False))
        daily = next(w for w in report['workflows'] if w['id'] == 'daily')
        self.assertEqual(daily['diagnosis'], 'inactive')

    def test_execution_without_a_valid_start_time_is_not_treated_as_recent(self):
        for started_at in (None, 'not-a-timestamp'):
            with self.subTest(started_at=started_at):
                request = self.transport()
                original = request.side_effect

                def call(url, *args):
                    result = original(url, *args)
                    if '/executions?' in url:
                        result['data'][0]['startedAt'] = started_at
                    return result

                request.side_effect = call
                report = self.inspect(request)
                daily = next(w for w in report['workflows'] if w['id'] == 'daily')
                self.assertEqual(daily['diagnosis'], 'active_without_recent_execution')
                self.assertEqual(daily['last_execution']['startedAt'], started_at)

    def test_unavailable_provider_logs_do_not_hide_n8n_evidence(self):
        request = self.transport()
        original = request.side_effect

        def call(url, *args):
            if 'railway.com' in url:
                raise HTTPError(url, 403, 'private-body', {}, None)
            return original(url, *args)

        request.side_effect = call
        report = self.inspect(request)
        self.assertEqual(report['railway']['status'], 'inconclusive')
        self.assertEqual(report['railway']['http_status'], 403)
        self.assertEqual(len(report['workflows']), 2)
        self.assertNotIn('private-', json.dumps(report))

    def test_missing_environment_or_unsafe_origin_fails_before_network(self):
        for changes in ({'DEPLOY_ENVIRONMENT': ''}, {'DEPLOY_ENVIRONMENT': 'dev'},
                        {'N8N_BASE_URL': 'http://n8n.example'},
                        {'N8N_BASE_URL': 'https://user:secret@n8n.example'}):
            request = Mock()
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.inspect(request, **changes)
            request.assert_not_called()


if __name__ == '__main__':
    unittest.main()
