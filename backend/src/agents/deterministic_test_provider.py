"""Deterministic LangChain provider used only by isolated browser tests."""

from uuid import uuid4

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage


class DeterministicCheckoutProvider:
    """Return real LangChain tool calls for the address aware checkout flow."""

    _affirmative = {"yes", "confirm", "confirm order", "yes, please"}

    def bind_tools(self, tools: list[object]) -> "DeterministicCheckoutProvider":
        self._tool_names = {getattr(tool, "name", "") for tool in tools}
        return self

    def invoke(self, messages: list[BaseMessage]) -> AIMessage:
        latest_index = next(
            (index for index in range(len(messages) - 1, -1, -1) if isinstance(messages[index], HumanMessage)),
            None,
        )
        latest = messages[latest_index] if latest_index is not None else None
        content = latest.content.strip().casefold() if latest and isinstance(latest.content, str) else ""
        if latest_index is not None and any(
            isinstance(message, AIMessage) and message.tool_calls
            for message in messages[latest_index + 1 :]
        ):
            return AIMessage(content="Your order review is ready in the secure checkout panel.")
        tool_name = "place_order" if content in self._affirmative else "confirm_order"
        if tool_name not in self._tool_names:
            raise RuntimeError("The deterministic test provider was not bound to the required checkout tool.")
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "name": tool_name,
                    "args": {},
                    "id": f"test-{uuid4().hex}",
                    "type": "tool_call",
                }
            ],
        )
