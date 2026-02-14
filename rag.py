import os
from lightrag import LightRAG, QueryParam
from lightrag.llm.openai import openai_complete_if_cache, openai_embed
import config


async def llm_model_func(prompt, system_prompt=None, history_messages=[], **kwargs):
    return await openai_complete_if_cache(
        config.LLM_MODEL,
        prompt,
        system_prompt=system_prompt,
        history_messages=history_messages,
        api_key=config.OPENAI_API_KEY,
        base_url="https://api.openai.com/v1",
        **kwargs,
    )


rag: LightRAG | None = None


async def init():
    global rag
    os.makedirs(config.LIGHTRAG_WORKING_DIR, exist_ok=True)
    rag = LightRAG(
        working_dir=config.LIGHTRAG_WORKING_DIR,
        llm_model_func=llm_model_func,
        embedding_func=openai_embed,
    )
    await rag.initialize_storages()


async def shutdown():
    if rag:
        await rag.finalize_storages()


async def insert_document(text: str, doc_id: str):
    await rag.ainsert(text, ids=[doc_id])


async def query(question: str, mode: str = "mix", history: list | None = None):
    param = QueryParam(mode=mode)
    if history:
        param.conversation_history = history
    return await rag.aquery(question, param=param)


async def delete_document(doc_id: str):
    await rag.adelete_by_doc_id(doc_id)
