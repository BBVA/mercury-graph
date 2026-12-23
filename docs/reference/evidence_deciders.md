# Deciders provided by the Mercury Graph Evidence module

A [Decider](evidence.md#mercury.graph.evidence.Decider) is an Agentic that answers one specific question from the
[Question](evidence.md#mercury.graph.evidence.Question) enum.

## Description Deciders

`DescribeNodeLitellmDecider` writes an initial node description from a mention and its paragraph. `UpdateDescriptionLitellmDecider`
revises an existing description with facts from a new paragraph. Both use LiteLLM and require their own `model` setting, such as
`ollama_chat/qwen3:8b` or `anthropic/<model-id>`. Provider credentials are read from the environment. For Ollama, set the optional
`completion.api_base` when the server does not use its default address.

Both Deciders use temperature 0 and return plain text. The Formalizer supplies the shared `max_description_length` limit in
characters (500 by default). A longer answer is cut at the last complete sentence within the limit. If no complete sentence fits,
the request fails.

To enable a question, configure its Decider in `deciders.jsonc`, set the matching `describe_node` or `update_description` key in
`formalizers.jsonc` to that Decider's name, and add its name to the Formalizer's `tools`. The new questions are disabled by default in
the endpoint template. Configuring them exposes the Formalizer capabilities; `EvidenceGraph.read_text` does not call them yet.

::: mercury.graph.evidence.deciders.Gl2Decider
::: mercury.graph.evidence.deciders.XNodesGl2Decider
::: mercury.graph.evidence.deciders.SystemOnePrompter
::: mercury.graph.evidence.deciders.LayaDecider
::: mercury.graph.evidence.deciders.JevDecider
::: mercury.graph.evidence.deciders.MatchNodeJevDecider
::: mercury.graph.evidence.deciders.MatchNodeLayaDecider
::: mercury.graph.evidence.deciders.MatchNodeSystemOnePrompter
::: mercury.graph.evidence.deciders.LitellmGenerativeDecider
::: mercury.graph.evidence.deciders.DescribeNodeLitellmDecider
::: mercury.graph.evidence.deciders.UpdateDescriptionLitellmDecider
::: mercury.graph.evidence.deciders.VerifyEdgeJevDecider
::: mercury.graph.evidence.deciders.VerifyEdgeLayaDecider
::: mercury.graph.evidence.deciders.VerifyEdgeSystemOnePrompter
