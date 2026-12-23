"""中轉端使用的 JSON 資料模型。"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TransferMessage(BaseModel):
    """來源端必須使用的固定 JSON 格式。"""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    action: str = Field(min_length=1)
    parameters: dict[str, Any]

