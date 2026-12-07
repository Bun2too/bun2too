"""Check local LangSmith configuration; --send emits one synthetic trace only."""
import argparse
import asyncio
import json
import logging
from pathlib import Path
import sys

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / 'crewai_agents' / '.env')

from crewai_agents.app import langsmith_trace as tracing, otel


async def read_back(client, run_id, destination):
    project_id = None
    error_type = None
    for attempt in range(5):
        try:
            if project_id is None:
                if 'address' in destination:
                    project = await client.sessions.resolve(**destination['address'])
                    project_id = str(project.session_id)
                else:
                    project = await client.aread_project(project_name=destination['project_name'])
                    project_id = str(project.id)
            run = await client.runs.retrieve(
                run_id=run_id, project_id=project_id, selects=['ID', 'END_TIME'],
            )
            if run.end_time:
                return True, None
        except Exception as exc:
            error_type = type(exc).__name__
        if attempt < 4:
            await asyncio.sleep(1)
    return False, error_type


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--send', action='store_true', help='Send and read back a synthetic trace; no LLM or publisher calls')
    args = parser.parse_args()
    # SDK errors can contain server response text; print only exception types.
    logging.getLogger('langsmith').setLevel(logging.CRITICAL)
    status = tracing.status()
    if not status['enabled'] or status.get('configuration') != 'ready':
        print(json.dumps(status))
        return 1
    if not args.send:
        print(json.dumps(status))
        return 0
    root_id = None
    try:
        with otel.span('crew-ai.langsmith.connection_check', {'diagnostic': True}):
            root_id = tracing.correlation().get('langsmith.run_id')
            with otel.span('task.trace_check', {'gen_ai.agent.name': 'diagnostic'}):
                tracing.event('diagnostic_completed', {'status': 'completed'})
        tracing.flush()
        if not root_id:
            raise RuntimeError('Trace was not created')
        verified, error_type = asyncio.run(read_back(tracing.client(), root_id, status['destination']))
        if verified:
            print(json.dumps({'status': 'verified', 'trace_id': root_id, 'destination': status['destination']}))
            return 0
        print(json.dumps({'status': 'not_verified', 'trace_id': root_id, 'error_type': error_type,
                          'export_errors': tracing.HEALTH['export_errors']}))
        return 1
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error_type': type(exc).__name__}))
        return 1


if __name__ == '__main__':
    sys.exit(main())
