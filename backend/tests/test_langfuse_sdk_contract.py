"""Exercise the installed SDK offline, isolated from global OTel/client state."""

import subprocess
import sys
import textwrap

import pytest


@pytest.mark.parametrize("mode", ["invoke", "ainvoke", "astream"])
def test_langgraph_observation_contract(mode):
    script = textwrap.dedent(
        """
        import asyncio
        import json
        import os
        from unittest.mock import patch

        import httpx
        import langfuse
        from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
        from langchain_core.messages import AIMessage, HumanMessage
        from langgraph.graph import END, START, MessagesState, StateGraph
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

        from deerflow.config.tracing_config import reset_tracing_config
        from deerflow.tracing import build_tracing_callbacks, inject_langfuse_metadata

        os.environ.update(LANGFUSE_TRACING="true", LANGFUSE_PUBLIC_KEY="pk-lf-offline",
                          LANGFUSE_SECRET_KEY="sk-lf-offline",
                          LANGFUSE_BASE_URL="https://langfuse.invalid",
                          LANGFUSE_TRACING_ENABLED="true", LANGFUSE_SAMPLE_RATE="1")
        for key in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
            os.environ[key] = "false"
        reset_tracing_config()
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        real_client = langfuse.Langfuse
        clients = []

        def client_factory(**kwargs):
            client = real_client(**kwargs, tracer_provider=provider, span_exporter=exporter,
                                 httpx_client=httpx.Client(transport=httpx.MockTransport(
                                     lambda request: httpx.Response(200, json={}))))
            clients.append(client)
            return client

        with patch.object(langfuse, "Langfuse", client_factory):
            callbacks = build_tracing_callbacks()
        model = FakeMessagesListChatModel(responses=[AIMessage(content="synthetic answer",
            usage_metadata={"input_tokens": 3, "output_tokens": 2, "total_tokens": 5})])

        async def answer(state, config):
            return {"messages": [await model.ainvoke(state["messages"], config)]}

        def sync_answer(state, config):
            return {"messages": [model.invoke(state["messages"], config)]}

        graph = StateGraph(MessagesState)
        graph.add_node("answer", sync_answer if MODE == "invoke" else answer)
        graph.add_edge(START, "answer")
        graph.add_edge("answer", END)
        agent = graph.compile()
        config = {"callbacks": callbacks, "run_name": "upgrade-contract"}
        inject_langfuse_metadata(config, thread_id="upgrade-session", user_id="upgrade-user",
            assistant_id="upgrade-contract", model_name="synthetic-model",
            environment="test", deerflow_trace_id="upgrade-request")
        inputs = {"messages": [HumanMessage(content="synthetic question")]}

        async def run():
            if MODE == "ainvoke":
                await agent.ainvoke(inputs, config)
            else:
                async for _ in agent.astream(inputs, config):
                    pass

        try:
            if MODE == "invoke":
                agent.invoke(inputs, config)
            else:
                asyncio.run(run())
            clients[0].flush()
            spans = exporter.get_finished_spans()
            roots = [span for span in spans if span.parent is None]
            assert len(roots) == 1, [(s.name, s.parent) for s in spans]
            root = roots[0]
            assert "synthetic question" in root.attributes["langfuse.observation.input"]
            assert "synthetic answer" in root.attributes["langfuse.observation.output"]
            generations = [s for s in spans if s.attributes.get("langfuse.observation.type") == "generation"]
            assert len(generations) == 1
            usage = json.loads(generations[0].attributes["langfuse.observation.usage_details"])
            assert usage["input"] == 3 and usage["output"] == 2
            for span in spans:
                assert span.context.trace_id == root.context.trace_id
                assert span.attributes["session.id"] == "upgrade-session"
                assert span.attributes["user.id"] == "upgrade-user"
                assert span.attributes["langfuse.trace.name"] == "upgrade-contract"
                assert set(span.attributes["langfuse.trace.tags"]) >= {"env:test", "model:synthetic-model"}
                assert json.loads(span.attributes["langfuse.observation.metadata.deerflow_trace_id"]) == "upgrade-request"
            ids = {s.context.span_id for s in spans}
            assert all(s.parent is None or s.parent.span_id in ids for s in spans)
        finally:
            clients[0].shutdown()
        """
    )
    result = subprocess.run([sys.executable, "-c", f"MODE = {mode!r}\n" + script], capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr
