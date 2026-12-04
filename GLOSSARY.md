# Model Playground

The Model Playground lets a user explore and evaluate AI agent capabilities.

## Language

**Conversation**

A sequence of messages that the user can continue with a follow-up.

**Artifact**

A work product that the agent creates for the user in a conversation. An artifact can have more than one version.

**Artifact version**

The saved result of one creation or revision of an artifact.

**Tool call**

One use of a tool by the agent during a conversation.

**CSV attachment**

One CSV file saved with a conversation. Follow-up messages can use the same file.

**Model run**

One attempt to answer a user message with a specific model and configuration. A tool can supply data for a second model request during that run.

**Run step**

One recorded part of a model run, such as a model request or Python execution.

**Comparison**

Two agent conversations that receive the same user messages. Each lane keeps its own replies and can use different settings.

**Eval case**

A test input with a rule for scoring the model response.
