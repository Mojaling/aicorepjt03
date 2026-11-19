"""Chroma 문서 검색. 실시간 온체인 사실을 문서로 대체하지 않는다."""
import hashlib
import math
import re
from collections import Counter
from pathlib import Path
from threading import Lock

from pydantic import Field

from app.domain import StrictModel
from app.schemas import Success, failure


class SearchDocuments(StrictModel):
    query: str=Field(min_length=2,max_length=1000)
    limit: int=Field(default=3,ge=1,le=5)


def hash_embedding(text: str) -> list[float]:
    text=" ".join(re.findall(r"[a-z0-9가-힣]+",text.lower()))
    features=Counter(text.split())
    for size in (2,3):
        features.update(text[i:i+size] for i in range(max(0,len(text)-size+1)) if " " not in text[i:i+size])
    vector=[0.0]*512
    for feature,count in features.items():
        index=int.from_bytes(hashlib.sha256(feature.encode()).digest()[:4],"big")%len(vector)
        vector[index]+=1+math.log(count)
    norm=math.sqrt(sum(value*value for value in vector)) or 1
    return [value/norm for value in vector]


class KnowledgeService:
    def __init__(self,settings):
        self.settings=settings
        self._lock=Lock()
        self._client=None

    @property
    def signature(self):
        return "openai:"+self.settings.rag_embedding_model if self.settings.rag_embedding_model else "chainnote-char-hash-512-v1"

    def embeddings(self,texts):
        if not self.settings.rag_embedding_model:
            return [hash_embedding(text) for text in texts]
        from langchain_openai import OpenAIEmbeddings
        model=OpenAIEmbeddings(model=self.settings.rag_embedding_model,api_key=self.settings.llm_api_key.get_secret_value(),
                               base_url=self.settings.llm_base_url,request_timeout=self.settings.llm_timeout_seconds,max_retries=0)
        return model.embed_documents(texts)

    def client(self):
        if self._client is None:
            import chromadb
            from chromadb.config import Settings as ChromaSettings
            self._client=chromadb.PersistentClient(path=str(self.settings.rag_index_path),settings=ChromaSettings(anonymized_telemetry=False))
        return self._client

    def status(self):
        return {"indexed":(self.settings.rag_index_path/"chroma.sqlite3").is_file(),"collection":self.settings.rag_collection,
                "embedding":"configured_model" if self.settings.rag_embedding_model else "local_character_hash",
                "course2_index_verified":False}

    def search(self,query: str,limit: int=3):
        if not (self.settings.rag_index_path/"chroma.sqlite3").is_file():
            return failure("NO_INDEX","문서 색인이 없습니다. 2회차 색인을 연결하거나 scripts/index_knowledge.py로 공개 참고 문서를 색인하세요.")
        try:
            with self._lock:
                client=self.client()
                try:
                    collection=client.get_collection(self.settings.rag_collection,embedding_function=None)
                except Exception:
                    return failure("NO_INDEX","지정한 문서 컬렉션이 없습니다.")
                count=collection.count()
                if count==0: return failure("NO_INDEX","문서 컬렉션이 비어 있습니다.")
                signature=(collection.metadata or {}).get("embedding_signature")
                if signature and signature!=self.signature:
                    return failure("EMBEDDING_MISMATCH","기존 색인과 검색 임베딩 설정이 다릅니다. 2회차에서 사용한 모델을 설정하세요.")
                result=collection.query(query_embeddings=self.embeddings([query]),n_results=min(limit,count),include=["documents","metadatas","distances"])
            passages=[]
            for identifier,text,metadata,distance in zip(result["ids"][0],result["documents"][0],result["metadatas"][0],result["distances"][0]):
                metadata=metadata or {}
                if not text or distance>0.85: continue
                passages.append({"id":identifier,"text":text,"title":metadata.get("title") or metadata.get("document") or "참고 문서",
                                 "document":metadata.get("document") or metadata.get("source") or "출처 미기재",
                                 "source":metadata.get("source") or "출처 미기재","distance":round(float(distance),6)})
            if not passages: return failure("NO_RESULT","질문에 대한 근거 문서를 찾지 못했습니다. 현재 토큰 상태를 추정하지 않습니다.")
            return Success(data={"query":query,"passages":passages,"embedding":self.signature,
                                 "notice":"문서 참고 정보이며 실시간 토큰 상태·안전·권한을 증명하지 않습니다."})
        except Exception:
            return failure("RAG_UNAVAILABLE","문서 검색에 실패했습니다. 색인과 기존 임베딩 모델의 설정을 확인하세요.")

    def index_documents(self,documents: list[dict]):
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        splitter=RecursiveCharacterTextSplitter(chunk_size=900,chunk_overlap=120)
        chunks=[]
        for document in documents:
            for position,text in enumerate(splitter.split_text(document["text"])):
                identifier=hashlib.sha256((document["document"]+":"+str(position)).encode()).hexdigest()[:32]
                chunks.append((identifier,text,{key:document[key] for key in ("document","source","title")}))
        if not chunks: raise ValueError("No documents to index")
        with self._lock:
            collection=self.client().get_or_create_collection(self.settings.rag_collection,embedding_function=None,
                metadata={"hnsw:space":"cosine","embedding_signature":self.signature,"provenance":"project_reference_documents"})
            if (collection.metadata or {}).get("embedding_signature")!=self.signature:
                raise ValueError("Existing collection uses a different embedding model")
            collection.upsert(ids=[row[0] for row in chunks],documents=[row[1] for row in chunks],
                              metadatas=[row[2] for row in chunks],embeddings=self.embeddings([row[1] for row in chunks]))
        return {"documents":len(documents),"chunks":len(chunks),"collection":self.settings.rag_collection,"embedding":self.signature}
