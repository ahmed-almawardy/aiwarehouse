from pydantic import BaseModel, Field


class MemorySettingsPatch(BaseModel):
    enabled: bool


class ConversationCreate(BaseModel):
    title: str = Field(default="New conversation", max_length=160)
