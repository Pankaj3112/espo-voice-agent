from livekit.agents import llm

from espo_voice_agent.agent import no_prefill


class _Fake:
    def __init__(self):
        self.seen = None

    def chat(self, *, chat_ctx, **kw):
        self.seen = chat_ctx
        return "stream"


def _roles(ctx):
    return [i.role for i in ctx.items if i.type == "message"]


def test_ends_with_assistant_gets_user_turn():
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="system", content="be Ava")
    ctx.add_message(role="user", content="add a lead")
    ctx.add_message(role="assistant", content="Searching for Sarah Miller...")
    m = no_prefill(_Fake())
    assert m.chat(chat_ctx=ctx) == "stream"
    assert _roles(m.seen)[-1] == "user"
    assert _roles(ctx)[-1] == "assistant"  # the session's own context is not changed


def test_trailing_system_instruction_is_ignored():
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="assistant", content="Hi, I'm Ava")
    ctx.add_message(role="system", content="tell the caller the job is done")
    m = no_prefill(_Fake())
    m.chat(chat_ctx=ctx)
    assert _roles(m.seen)[-1] == "user"


def test_user_last_is_untouched():
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="assistant", content="Hi")
    ctx.add_message(role="user", content="add a lead")
    m = no_prefill(_Fake())
    m.chat(chat_ctx=ctx)
    assert m.seen is ctx
