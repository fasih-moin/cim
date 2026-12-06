"""Phase 2 worker: a Claude model whose only tools are the broker's (design §8).

`model` asks the model for one turn (`AnthropicModelClient`, or `ScriptedModelClient` in tests
and CI, which never call the API). `loop` runs a task: a session on the broker, the broker's
tools offered to the model, each tool call made through the broker, every turn logged.
"""
