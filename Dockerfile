FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
# .dockerignore 已排除 .git / .env / .env.*，镜像内不含任何历史凭据或运行时配置
COPY . .
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
# 所有敏感项（SECRET_KEY、DB_USER、DB_PASSWORD、DEEPSEEK_API_KEY）一律在运行时注入，
# 例如：docker run --env-file /path/outside/repo/.env ... 或 -e KEY=VALUE
# 镜像层内不写入、不烘焙任何密钥。
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
