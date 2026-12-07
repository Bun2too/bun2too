import argparse
import io
import json
import unittest
from contextlib import nullcontext, redirect_stdout
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from scripts import check_langsmith as probe


class LangSmithProbeTests(unittest.TestCase):
    def setUp(self):
        self.project_id = uuid4()
        self.run_id = str(uuid4())
        self.client = SimpleNamespace(
            aread_project=AsyncMock(return_value=SimpleNamespace(id=self.project_id)),
            sessions=SimpleNamespace(resolve=AsyncMock(
                return_value=SimpleNamespace(session_id=self.project_id),
            )),
            runs=SimpleNamespace(retrieve=AsyncMock(
                return_value=SimpleNamespace(end_time='completed'),
            )),
        )

    def run_probe(self, destination, send=True):
        output = io.StringIO()
        with (
            patch.object(probe.argparse.ArgumentParser, 'parse_args', return_value=argparse.Namespace(send=send)),
            patch.object(probe.tracing, 'status', return_value={
                'enabled': True, 'configuration': 'ready', 'destination': destination,
            }),
            patch.object(probe.tracing, 'client', return_value=self.client),
            patch.object(probe.tracing, 'flush'),
            patch.object(probe.asyncio, 'sleep', new_callable=AsyncMock),
            patch.object(probe.tracing, 'correlation', return_value={'langsmith.run_id': self.run_id}),
            patch.object(probe.tracing, 'event'),
            patch.object(probe.otel, 'span', side_effect=lambda *args: nullcontext()),
            redirect_stdout(output),
        ):
            result = probe.main()
        return result, json.loads(output.getvalue())

    def assert_retrieved(self):
        self.client.runs.retrieve.assert_awaited_once_with(
            run_id=self.run_id, project_id=str(self.project_id), selects=['ID', 'END_TIME'],
        )

    def test_project_read_back_resolves_uuid(self):
        result, output = self.run_probe({'project_name': 'crew-ai-test'})
        self.assertEqual((result, output['status']), (0, 'verified'))
        self.client.aread_project.assert_awaited_once_with(project_name='crew-ai-test')
        self.client.sessions.resolve.assert_not_awaited()
        self.assert_retrieved()

    def test_agent_read_back_resolves_backing_session(self):
        address = {'kind': 'AGENT', 'id': 'crew-ai-test', 'environment': 'LOCAL'}
        result, output = self.run_probe({'address': address})
        self.assertEqual((result, output['status']), (0, 'verified'))
        self.client.sessions.resolve.assert_awaited_once_with(**address)
        self.client.aread_project.assert_not_awaited()
        self.assert_retrieved()

    def test_status_only_does_not_read_remote(self):
        result, output = self.run_probe({'project_name': 'crew-ai-test'}, send=False)
        self.assertEqual((result, output['configuration']), (0, 'ready'))
        self.client.aread_project.assert_not_awaited()
        self.client.runs.retrieve.assert_not_awaited()

    def test_read_back_polls_until_end_time_without_resolving_again(self):
        self.client.runs.retrieve.side_effect = [
            RuntimeError('remote response is private'),
            SimpleNamespace(end_time=None),
            SimpleNamespace(end_time='completed'),
        ]
        result, output = self.run_probe({'project_name': 'crew-ai-test'})
        self.assertEqual((result, output['status']), (0, 'verified'))
        self.assertEqual(self.client.runs.retrieve.await_count, 3)
        self.client.aread_project.assert_awaited_once()

    def test_read_back_reports_only_exception_type_after_five_attempts(self):
        self.client.runs.retrieve.side_effect = RuntimeError('remote response is private')
        result, output = self.run_probe({'project_name': 'crew-ai-test'})
        self.assertEqual((result, output['status'], output['error_type']), (1, 'not_verified', 'RuntimeError'))
        self.assertEqual(self.client.runs.retrieve.await_count, 5)
        self.assertNotIn('remote response is private', json.dumps(output))
