"""A fake model that plays a fixed script of moves, so the agent can be tested without an API."""

from collections.abc import Callable
from typing import Any

from pydantic_ai import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

type Move = Callable[[AgentInfo], ModelResponse]


def try_fix(**args: Any) -> Move:
    return lambda info: ModelResponse(parts=[ToolCallPart("try_fix", args)])


def answer(recommended_trial: int | None) -> Move:
    diagnosis = {"problem": "...", "recommended_trial": recommended_trial, "explanation": "..."}
    return lambda info: ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, diagnosis)])


class ScriptedModel(FunctionModel):
    """Makes the given moves in order and keeps every request it received."""

    def __init__(self, *moves: Move) -> None:
        self.moves = list(moves)
        self.requests: list[list[ModelMessage]] = []
        super().__init__(self.respond, model_name="scripted")

    def respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.requests.append(messages)
        return self.moves.pop(0)(info)

    def last_parts(self, request: int) -> list[Any]:
        return list(self.requests[request][-1].parts)
