import os
from dotenv import load_dotenv
from langchain_ollama import ChatOllama

load_dotenv() # .env의 값을 환경변수로 불러오기

def get_llm():
    model = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
    # ChatOllama: Ollama에 말을 거는 대화형 LLM 객체
    return ChatOllama(model=model, temperature=0)

if __name__ == "__main__":
    llm = get_llm()
    
    # llm.invoke(): LLM을 한 번 호출한다
    reply = llm.invoke("너는 돈워리 결제 문의 도우미야. 한 문장으로 자기소개 해 줘")
    print(type(reply).__name__)
    print(reply.content)