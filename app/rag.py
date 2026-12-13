import os
import jieba
import requests
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from app import models
from app.config import settings, is_deepseek_configured
# 从 dependencies 导入，避免 app.rag <-> app.main 的循环导入
from app.dependencies import get_current_user

router = APIRouter()


# ================= 1. 初始化：启动时建索引（外脑要求的重点） =================
class RagEngine:
    def __init__(self, filepath):
        self.chunks = []
        self.vectorizer = TfidfVectorizer()
        self.tfidf_matrix = None
        self.load_and_build_index(filepath)

    def load_and_build_index(self, filepath):
        if not os.path.exists(filepath):
            print("⚠️ 找不到知识库文件")
            return

        with open(filepath, "r", encoding="utf-8") as f:
            text = f.read()

        # 简单的段落切块 + 重叠（模拟企业级Chunk）
        paragraphs = text.split("\n")
        for p in paragraphs:
            if p.strip():
                self.chunks.append(p.strip())

        if self.chunks:
            # 用 jieba 分词并构建 TF-IDF 矩阵，存入内存
            corpus = [" ".join(jieba.cut(c)) for c in self.chunks]
            self.tfidf_matrix = self.vectorizer.fit_transform(corpus)
            print(f"✅ 知识库加载成功，共 {len(self.chunks)} 个文本块。")


# 将引擎实例化为全局变量（服务启动时执行）
FILE_PATH = os.path.join(os.path.dirname(__file__), "..", "knowledge.txt")
engine = RagEngine(FILE_PATH)


# ================= 2. 数据模型 =================
class RagRequest(BaseModel):
    question: str
    top_k: int = 1


# ================= 3. 检索与生成核心接口 =================
@router.post("/rag_chat", tags=["AI 对话"])
def rag_chat(request: RagRequest, current_user: models.User = Depends(get_current_user)):
    if not engine.chunks:
        raise HTTPException(status_code=500, detail="知识库未加载")

    # 1. 对用户问题进行分词，并用已建好的 vectorizer 转换
    query_cut = " ".join(jieba.cut(request.question))
    query_vector = engine.vectorizer.transform([query_cut])

    # 2. 计算余弦相似度
    similarities = cosine_similarity(query_vector, engine.tfidf_matrix)[0]

    # 3. 防幻觉阈值判断（如果最高分都小于 0.1，说明完全无关）
    if max(similarities) < 0.1:
        return {
            "answer": "抱歉，知识库中未找到与该问题相关的资料。",
            "sources": []
        }

    # 4. 召回 Top-K
    top_indices = similarities.argsort()[-request.top_k:][::-1]
    retrieved_chunks = [engine.chunks[i] for i in top_indices]
    context = "\n".join(retrieved_chunks)

    # 5. 构造防注入的 Prompt
    if not is_deepseek_configured():
        return {
            "answer": "DeepSeek API Key 未配置，暂无法生成回答。以下为检索到的参考资料。",
            "sources": retrieved_chunks,
        }
    url = f"{settings.deepseek_base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {settings.deepseek_api_key}", "Content-Type": "application/json"}

    prompt = f"""你是一个严谨的问答助手。请仅根据以下【参考资料】回答用户问题。
如果参考资料中不包含答案，请直接回答“未找到相关信息”，严禁自行编造。

【参考资料】：
{context}

【用户问题】：
{request.question}
"""
    data = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": prompt}]
    }

    try:
        response = requests.post(url, headers=headers, json=data, timeout=30)
        response.raise_for_status()
        answer = response.json()["choices"][0]["message"]["content"]

        # 6. 返回答案和引用溯源
        return {
            "answer": answer,
            "sources": retrieved_chunks  # 返回命中的原文片段
        }
    except Exception as e:
        return {"error": str(e)}
