"""Семантические векторы русских отзывов. Веса общие для всех запросов процесса."""

from functools import lru_cache
from threading import Lock

MODEL_ID = "cointegrated/rubert-tiny2"
REVISION = "e8ed3b0c8bbf4fb6984c3de043bf7d2f4e5969ae"
VERSION = f"{MODEL_ID}@{REVISION[:8]}-cls512"
DIMENSION = 312
BATCH_SIZE = 16
_inference_lock = Lock()


@lru_cache(maxsize=1)
def _load():
    from transformers import AutoModel, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, revision=REVISION)
    model = AutoModel.from_pretrained(MODEL_ID, revision=REVISION).eval()
    return tokenizer, model


def encode(texts: list[str]) -> list[list[float]]:
    import torch

    # Ограничиваем пиковую память и исключаем одновременную загрузку двух копий.
    vectors = []
    with _inference_lock, torch.inference_mode():
        tokenizer, model = _load()
        for start in range(0, len(texts), BATCH_SIZE):
            batch = tokenizer(
                texts[start : start + BATCH_SIZE],
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            )
            cls = model(**batch).last_hidden_state[:, 0, :]
            vectors.extend(torch.nn.functional.normalize(cls, dim=1).tolist())
    return vectors
