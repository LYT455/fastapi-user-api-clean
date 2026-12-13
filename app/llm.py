import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import settings, is_deepseek_configured

router = APIRouter()


class ChatRequest(BaseModel):
    prompt: str


@router.post("/chat")
def chat_with_ai(request: ChatRequest):
    # Key 统一从配置读取；阶段 1 仍为占位，未配置时明确报错
    if not is_deepseek_configured():
        raise HTTPException(status_code=503, detail="DeepSeek API Key 未配置，AI 对话接口暂不可用")

    url = f"{settings.deepseek_base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.deepseek_api_key}",
        "Content-Type": "application/json"
    }
    data = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": request.prompt}]
    }

    try:
        response = requests.post(url, headers=headers, json=data, timeout=30)
        response.raise_for_status()
        result = response.json()
        answer = result["choices"][0]["message"]["content"]
        return {"answer": answer}
    except Exception as e:
        return {"error": str(e)}