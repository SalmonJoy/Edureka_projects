"""Explicit safety double for tests of existing client behavior, not rail behavior."""


class AllowGuardrails:
    async def check(self, task, context, *, model, candidate=None):
        pass

    async def aclose(self):
        pass
