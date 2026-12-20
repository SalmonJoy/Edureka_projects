"""Exercise the real ChatOpenAI adapter without any network calls."""

import json
import unittest
from unittest.mock import patch

import httpx

from langGraph_PoC.clients import WorkflowClients, WorkflowError
from langGraph_PoC.config import Settings
from langGraph_PoC.tests.safety_helpers import AllowGuardrails
from langGraph_PoC.tests.test_workflow import EMPLOYEE, extracted


def completion(content):
    return {
        "id": "chatcmpl-test", "object": "chat.completion", "created": 1,
        "model": "openai/gpt-oss-20b",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {
            "role": "assistant", "content": content,
            "reasoning": "private model reasoning",
            "reasoning_details": [{"text": "private detailed reasoning"}],
        }}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
    }


class OpenRouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_request_and_local_api_credentials_are_separate(self):
        requests = []

        async def send(http, request, **kwargs):
            requests.append(request)
            if request.url.host == "127.0.0.1":
                return httpx.Response(200, json=EMPLOYEE, request=request)
            return httpx.Response(200, json=completion(extracted().model_dump_json()), request=request)

        clients = WorkflowClients(Settings(openrouter_api_key="router-test-secret"), guardrails=AllowGuardrails())
        try:
            with patch.object(httpx.AsyncClient, "send", new=send):
                result = await clients.extract_request({"request": "Leave November 10-12"})
                await clients.get_employee()
            self.assertEqual(result, extracted())
            model_request, local_request = requests
            self.assertEqual(str(model_request.url), "https://openrouter.ai/api/v1/chat/completions")
            self.assertEqual(model_request.headers["authorization"], "Bearer router-test-secret")
            body = json.loads(model_request.content)
            self.assertEqual(body["model"], "openai/gpt-oss-20b")
            self.assertEqual(body["temperature"], 0)
            self.assertEqual(body["reasoning"], {"exclude": True})
            self.assertEqual(model_request.extensions["timeout"]["read"], 120)
            self.assertNotIn("router-test-secret", json.dumps(body))
            self.assertNotIn("authorization", local_request.headers)
            self.assertEqual(local_request.extensions["timeout"]["read"], 10)
        finally:
            await clients.aclose()
        self.assertTrue(clients.http.is_closed)
        self.assertTrue(clients._model_async_http.is_closed)
        self.assertTrue(clients._model_sync_http.is_closed)

    async def test_final_answer_only_is_consumed(self):
        async def send(http, request, **kwargs):
            return httpx.Response(200, json=completion("Final answer"), request=request)

        clients = WorkflowClients(Settings(openrouter_api_key="router-test-secret"), guardrails=AllowGuardrails())
        try:
            with patch.object(httpx.AsyncClient, "send", new=send):
                self.assertEqual(await clients.success_message({}), "Final answer")
        finally:
            await clients.aclose()

    async def test_sdk_errors_are_sanitized_without_automatic_retries(self):
        for outcome in (401, 429, 500, "timeout"):
            with self.subTest(outcome=outcome):
                calls = []

                async def send(http, request, **kwargs):
                    calls.append(request)
                    if outcome == "timeout":
                        raise httpx.ReadTimeout("router-test-secret", request=request)
                    return httpx.Response(outcome, request=request, json={
                        "error": {"message": "router-test-secret sensitive provider failure", "type": "test"},
                    })

                clients = WorkflowClients(Settings(openrouter_api_key="router-test-secret"), guardrails=AllowGuardrails())
                try:
                    with patch.object(httpx.AsyncClient, "send", new=send):
                        with self.assertRaisesRegex(WorkflowError, "OpenRouter request failed") as caught:
                            await clients.success_message({})
                    self.assertNotIn("router-test-secret", str(caught.exception))
                    self.assertEqual(len(calls), 1)
                finally:
                    await clients.aclose()

    async def test_injected_model_and_http_client_remain_caller_owned(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="OK")))
        async with httpx.AsyncClient() as http:
            clients = WorkflowClients(Settings(openrouter_api_key="unused"), model=model, http_client=http, guardrails=AllowGuardrails())
            self.assertEqual(await clients.success_message({}), "OK")
            await clients.aclose()
            self.assertFalse(http.is_closed)
            self.assertIsNone(clients._model_async_http)


if __name__ == "__main__":
    unittest.main()
