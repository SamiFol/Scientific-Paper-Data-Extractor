import chromadb
from chromadb.config import Settings

col = chromadb.PersistentClient(
    ".rag_store", settings=Settings(anonymized_telemetry=False)
).get_collection("papers_default")
d = col.get(include=["documents", "metadatas"])
with open("chunks.txt", "w", encoding="utf-8") as f:
    for text, m in zip(d["documents"], d["metadatas"]):
        f.write(f"### {m['name']} p.{m['page']}\n{text}\n\n")
print(len(d["documents"]), "chunks")