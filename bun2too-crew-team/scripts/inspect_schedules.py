"""Read n8n activation/execution metadata and classified Railway logs; never run workflows."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import quote, urlencode

from scripts.recover_marketing import RecoveryError, clean, fields, http_json, origin

ROOT = Path(__file__).resolve().parents[1]
RAILWAY = 'https://backboard.railway.com/graphql/v2'
LOG_WINDOW_START = datetime(2026, 11, 25, 6, 0, tzinfo=timezone.utc)


def log_signals(row):
    message = str(row.get('message', '')).lower()
    signals = []
    if 'deactivat' in message:
        signals.append('workflow_deactivated')
    if 'activat' in message and any(word in message for word in ('fail', 'error')):
        signals.append('activation_error')
    if 'issue on initial workflow activation try' in message:
        signals.append('activation_error')
    if 'blocked by policy' in message:
        signals.append('activation_blocked_by_policy')
    if 'trigger' in message and any(word in message for word in ('fail', 'error')):
        signals.append('trigger_error')
    if any(word in message for word in ('sigterm', 'sigkill', 'shutting down', 'out of memory')):
        signals.append('process_termination')
    if any(word in message for word in ('start active workflows', 'initializing n8n')):
        signals.append('process_startup')
    if any(word in message for word in ('eacces', 'database is locked', 'sqlite_busy')):
        signals.append('storage_error')
    if 'license' in message and any(word in message for word in ('expired', 'error', 'fail')):
        signals.append('license_error')
    return {'timestamp': row.get('timestamp'), 'signals': signals} if signals else None


def railway_logs(env, request, instant):
    required = ('RAILWAY_API_TOKEN', 'RAILWAY_PROJECT_ID', 'RAILWAY_ENVIRONMENT_ID', 'N8N_SERVICE_ID')
    if not all(env.get(key) for key in required):
        return {'status': 'not_configured'}
    headers = {'Authorization': 'Bearer ' + env['RAILWAY_API_TOKEN']}

    def query(text, variables, field):
        result = request(RAILWAY, headers, 'POST', {'query': text, 'variables': variables})
        if result.get('errors') or not isinstance(result.get('data'), dict):
            raise ValueError('Railway query failed; response body withheld')
        return result['data'][field]

    try:
        deployments = query('query($input: DeploymentListInput!) { deployments(input: $input, first: 3) '
            '{ edges { node { id status createdAt } } } }',
            {'input': {'projectId': env['RAILWAY_PROJECT_ID'], 'serviceId': env['N8N_SERVICE_ID'],
                       'environmentId': env['RAILWAY_ENVIRONMENT_ID']}}, 'deployments')
        report = []
        for edge in deployments['edges']:
            deployment = fields(edge['node'], ('id', 'status', 'createdAt'))
            logs = query('query($id: String!, $startDate: DateTime!, $endDate: DateTime!) '
                         '{ deploymentLogs(deploymentId: $id, limit: 500, startDate: $startDate, '
                         'endDate: $endDate) { timestamp message severity } }',
                         {'id': deployment['id'], 'startDate': LOG_WINDOW_START.isoformat(),
                          'endDate': instant.astimezone(timezone.utc).isoformat()}, 'deploymentLogs')
            deployment['log_rows_examined'] = len(logs)
            deployment['oldest_log_at'] = min((r['timestamp'] for r in logs), default=None)
            deployment['newest_log_at'] = max((r['timestamp'] for r in logs), default=None)
            deployment['log_signals'] = [signal for row in logs if (signal := log_signals(row))]
            report.append(deployment)
        return {'status': 'inspected', 'deployments': report,
                'coverage': 'Logs from 2026-11-25 00:00 America/Chicago through inspection time; '
                            'latest three deployments, at most 500 rows each. Missing signals are inconclusive.'}
    except Exception as exc:
        return {'status': 'inconclusive', 'error_type': type(exc).__name__,
                'http_status': exc.code if isinstance(exc, HTTPError) else None}


def inspect(env, request=http_json, instant=None):
    if env.get('DEPLOY_ENVIRONMENT') not in {'production', 'qa'}:
        raise ValueError('Choose production or qa explicitly')
    if not env.get('N8N_API_KEY'):
        raise ValueError('Missing N8N_API_KEY')
    try:
        base = origin(env.get('N8N_BASE_URL', ''))
    except RecoveryError as exc:
        raise ValueError(str(exc)) from None
    headers = {'X-N8N-API-KEY': env['N8N_API_KEY']}
    workflows, path = [], '/api/v1/workflows?limit=100'
    for _ in range(5):
        page = request(base + path, headers)
        workflows.extend(page['data'])
        if not page.get('nextCursor'):
            break
        path = '/api/v1/workflows?' + urlencode({'limit': 100, 'cursor': page['nextCursor']})
    else:
        raise ValueError('Workflow discovery exceeded five pages')
    instant = instant or datetime.now(timezone.utc)
    report = {'environment': env['DEPLOY_ENVIRONMENT'], 'observed_at': instant.isoformat(), 'workflows': []}
    for source in sorted((ROOT / 'n8n').glob('*.json')):
        template = json.loads(source.read_text())
        if not any(n['type'] == 'n8n-nodes-base.scheduleTrigger' for n in template['nodes']):
            continue
        name = template['name'].replace('__DEPLOY_ENVIRONMENT__', env['DEPLOY_ENVIRONMENT'])
        matches = [w for w in workflows if w['name'] == name]
        if len(matches) != 1:
            report['workflows'].append({'name': name, 'diagnosis': 'missing' if not matches else 'duplicate_name'})
            continue
        workflow = request(base + '/api/v1/workflows/' + quote(str(matches[0]['id']), safe=''), headers)
        summary = fields(workflow, ('id', 'name', 'active', 'isArchived', 'updatedAt', 'versionId', 'activeVersionId'))
        summary['settings'] = fields(workflow.get('settings') or {}, ('timezone', 'errorWorkflow'))
        page = request(base + '/api/v1/executions?' + urlencode(
            {'workflowId': workflow['id'], 'limit': 1, 'includeData': 'false'}), headers)
        latest = page['data'][0] if page['data'] else None
        summary['last_execution'] = fields(latest, ('id', 'status', 'startedAt', 'stoppedAt')) if latest else None
        started_at = latest.get('startedAt') if latest else None
        try:
            completed_at = datetime.fromisoformat(started_at.replace('Z', '+00:00')) if started_at else None
            if completed_at and completed_at.tzinfo is None:
                completed_at = completed_at.replace(tzinfo=timezone.utc)
            age = (instant - completed_at).total_seconds() if completed_at else None
        except (AttributeError, TypeError, ValueError):
            age = None
        summary['diagnosis'] = ('archived' if workflow.get('isArchived') else
            'inactive' if workflow.get('active') is False else
            'activation_state_unknown' if workflow.get('active') is not True else
            'active_without_recent_execution' if age is None or age > 93600 else 'recent_execution')
        report['workflows'].append(summary)
    report['railway'] = railway_logs(env, request, instant)
    return clean(report, env)


if __name__ == '__main__':
    try:
        print(json.dumps(inspect(os.environ), sort_keys=True))
    except Exception as exc:
        print('Schedule inspection failed: ' + type(exc).__name__ +
              (f' HTTP {exc.code}' if isinstance(exc, HTTPError) else '') +
              '; response body withheld; no mutations performed', file=sys.stderr)
        sys.exit(1)
